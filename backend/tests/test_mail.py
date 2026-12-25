from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.mail.dispatcher import MAX_ATTEMPTS, dispatch_pending
from app.mail.models import OutboxStatus
from app.mail.rendering import render_email
from app.mail.sender import MemorySender, OutgoingEmail, SmtpSender
from app.mail.service import enqueue_email
from tests.conftest import outbox

CONTEXT = {"login_link": "http://app.test/login"}


async def _enqueue(session: AsyncSession) -> None:
    await enqueue_email(
        session, to="pessoa@example.com", template="account_exists", context=CONTEXT
    )
    await session.commit()


async def test_dispatch_sends_and_wipes_body(
    session: AsyncSession, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _enqueue(session)
    sender = MemorySender()

    assert await dispatch_pending(session_factory, sender) == 1

    [message] = sender.sent
    assert message.to == "pessoa@example.com"
    assert message.subject == "Tentativa de cadastro com o seu e-mail"
    assert "http://app.test/login" in message.text
    assert message.html and "<html" in message.html

    [entry] = await outbox(session)
    assert entry.status == OutboxStatus.SENT.value
    assert entry.sent_at is not None
    assert entry.body_text is None and entry.body_html is None

    assert await dispatch_pending(session_factory, sender) == 0  # não reenvia


async def test_failures_are_retried_with_backoff_then_given_up(
    session: AsyncSession, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _enqueue(session)
    sender = MemorySender(fail_with=ConnectionRefusedError("smtp fora do ar"))

    await dispatch_pending(session_factory, sender)
    [entry] = await outbox(session)
    assert entry.status == OutboxStatus.PENDING.value
    assert entry.attempts == 1
    assert entry.next_attempt_at > datetime.now(UTC)
    assert entry.last_error is not None and "ConnectionRefusedError" in entry.last_error
    assert entry.body_text is not None  # ainda será reenviado

    # Ainda não venceu o backoff: nada é tentado.
    await dispatch_pending(session_factory, sender)
    [entry] = await outbox(session)
    assert entry.attempts == 1

    for _ in range(MAX_ATTEMPTS - 1):
        entry.next_attempt_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
        await dispatch_pending(session_factory, sender)
        [entry] = await outbox(session)

    assert entry.status == OutboxStatus.FAILED.value
    assert entry.attempts == MAX_ATTEMPTS
    assert entry.body_text is None and entry.body_html is None


def test_smtp_message_is_multipart_with_text_and_html(settings: Settings) -> None:
    mime = SmtpSender(settings)._mime(
        OutgoingEmail(to="a@example.com", subject="Olá", text="texto", html="<p>html</p>")
    )
    assert mime["To"] == "a@example.com"
    assert mime["From"] == settings.email_from
    assert mime.get_content_type() == "multipart/alternative"
    assert [part.get_content_type() for part in mime.iter_parts()] == ["text/plain", "text/html"]


def test_unknown_template_is_rejected() -> None:
    with pytest.raises(ValueError, match="desconhecido"):
        render_email("nao_existe", {})
