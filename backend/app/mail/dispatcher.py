"""Envio dos e-mails da caixa de saída, com novas tentativas e backoff.

Várias instâncias podem rodar ao mesmo tempo: cada lote é reservado com
`FOR UPDATE SKIP LOCKED`, então um e-mail nunca é pego por dois despachantes.
"""

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.db import tenancy
from app.mail.models import EmailAttachment, EmailOutbox, OutboxStatus
from app.mail.sender import EmailSender, OutgoingAttachment, OutgoingEmail

log = get_logger("app")

MAX_ATTEMPTS = 6
BATCH_SIZE = 20


def _backoff(attempts: int) -> timedelta:
    # 30s, 1min, 2min, 4min, 8min…
    return timedelta(seconds=30 * 2 ** (attempts - 1))


async def dispatch_pending(
    session_factory: async_sessionmaker[AsyncSession], sender: EmailSender
) -> int:
    """Envia um lote de e-mails pendentes. Retorna quantos foram enviados."""
    sent = 0
    async with session_factory(info=tenancy.scope_info(tenancy.SYSTEM)) as session:
        now = datetime.now(UTC)
        batch = (
            await session.scalars(
                select(EmailOutbox)
                .where(
                    EmailOutbox.status == OutboxStatus.PENDING.value,
                    # Relógio do banco: o mesmo que preencheu `next_attempt_at` por padrão.
                    EmailOutbox.next_attempt_at <= func.clock_timestamp(),
                )
                .order_by(EmailOutbox.created_at)
                .limit(BATCH_SIZE)
                .with_for_update(skip_locked=True)
            )
        ).all()

        ids = [entry.id for entry in batch]
        files: dict[object, list[OutgoingAttachment]] = {}
        if ids:
            for item in await session.scalars(
                select(EmailAttachment).where(EmailAttachment.outbox_id.in_(ids))
            ):
                files.setdefault(item.outbox_id, []).append(
                    OutgoingAttachment(item.filename, item.content_type, item.content)
                )
        done: list[object] = []

        for entry in batch:
            try:
                await sender.send(
                    OutgoingEmail(
                        to=", ".join(entry.recipients or [entry.to_address]),
                        subject=entry.subject,
                        text=entry.body_text or "",
                        html=entry.body_html,
                        attachments=tuple(files.get(entry.id, [])),
                    )
                )
            except Exception as exc:
                entry.attempts += 1
                # Só o tipo e uma mensagem curta: respostas de SMTP podem ecoar dados.
                entry.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
                if entry.attempts >= MAX_ATTEMPTS:
                    entry.status = OutboxStatus.FAILED.value
                    entry.body_text = entry.body_html = None
                    done.append(entry.id)
                    log.error("email_failed", outbox_id=str(entry.id), template=entry.template)
                else:
                    entry.next_attempt_at = now + _backoff(entry.attempts)
                    log.warning(
                        "email_retry_scheduled",
                        outbox_id=str(entry.id),
                        attempts=entry.attempts,
                        error=type(exc).__name__,
                    )
                continue

            entry.status = OutboxStatus.SENT.value
            entry.sent_at = datetime.now(UTC)
            entry.attempts += 1
            entry.body_text = entry.body_html = None
            done.append(entry.id)
            sent += 1
            log.info("email_sent", outbox_id=str(entry.id), template=entry.template)

        if done:
            # Os anexos (dados do relatório) não ficam guardados depois do envio.
            await session.execute(
                delete(EmailAttachment).where(EmailAttachment.outbox_id.in_(done))
            )
        await session.commit()
    return sent


class EmailDispatcher:
    """Laço em segundo plano iniciado no lifespan da aplicação."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sender: EmailSender,
        interval_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._sender = sender
        self._interval = interval_seconds
        self._task: asyncio.Task[None] | None = None

    async def _run(self) -> None:
        while True:
            try:
                await dispatch_pending(self._session_factory, self._sender)
            except Exception:
                log.exception("email_dispatch_error")
            await asyncio.sleep(self._interval)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="email-dispatcher")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
