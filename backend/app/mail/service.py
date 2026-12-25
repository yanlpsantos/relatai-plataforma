import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.mail.models import EmailAttachment, EmailOutbox
from app.mail.rendering import render_email


@dataclass(frozen=True, slots=True)
class Attachment:
    filename: str
    content_type: str
    content: bytes


async def enqueue_email(
    session: AsyncSession,
    *,
    to: str,
    template: str,
    context: dict[str, Any],
    organization_id: uuid.UUID | None = None,
    subject: str | None = None,
    recipients: Sequence[str] | None = None,
    attachments: Sequence[Attachment] = (),
) -> EmailOutbox:
    """Renderiza e coloca o e-mail na caixa de saída. Quem chama controla o commit.

    `recipients`: vários destinatários no mesmo e-mail (`to` é o primeiro); `attachments`:
    arquivos anexos, guardados até o envio terminar."""
    rendered = render_email(template, context, subject=subject)
    entry = EmailOutbox(
        organization_id=organization_id,
        to_address=to,
        recipients=list(recipients) if recipients else None,
        template=template,
        subject=rendered.subject,
        body_text=rendered.text,
        body_html=rendered.html,
    )
    session.add(entry)
    await session.flush()
    for item in attachments:
        session.add(
            EmailAttachment(
                outbox_id=entry.id,
                filename=item.filename,
                content_type=item.content_type,
                content=item.content,
            )
        )
    if attachments:
        await session.flush()
    return entry
