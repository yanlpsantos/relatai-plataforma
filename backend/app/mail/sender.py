"""Remetentes de e-mail. O despachante só conhece o protocolo `EmailSender`."""

from dataclasses import dataclass, field
from email.message import EmailMessage as MimeMessage
from email.utils import formatdate, make_msgid
from typing import Protocol

import aiosmtplib

from app.core.config import EmailBackend, Settings
from app.core.logging import get_logger

log = get_logger("app")


@dataclass(frozen=True, slots=True)
class OutgoingAttachment:
    filename: str
    content_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    # Um ou mais destinatários, separados por vírgula.
    to: str
    subject: str
    text: str
    html: str | None = None
    attachments: tuple[OutgoingAttachment, ...] = ()


class EmailSender(Protocol):
    async def send(self, message: OutgoingEmail) -> None: ...


class SmtpSender:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _mime(self, message: OutgoingEmail) -> MimeMessage:
        mime = MimeMessage()
        mime["From"] = self.settings.email_from
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime["Date"] = formatdate(localtime=False)
        mime["Message-ID"] = make_msgid(domain="relatai")
        mime.set_content(message.text)
        if message.html:
            mime.add_alternative(message.html, subtype="html")
        for item in message.attachments:
            maintype, _, subtype = item.content_type.partition("/")
            mime.add_attachment(
                item.content, maintype=maintype, subtype=subtype, filename=item.filename
            )
        return mime

    async def send(self, message: OutgoingEmail) -> None:
        s = self.settings
        await aiosmtplib.send(
            self._mime(message),
            hostname=s.smtp_host,
            port=s.smtp_port,
            username=s.smtp_username,
            password=s.smtp_password.get_secret_value() if s.smtp_password else None,
            start_tls=s.smtp_starttls,
            use_tls=s.smtp_ssl,
            timeout=s.smtp_timeout_seconds,
        )


class ConsoleSender:
    """Desenvolvimento sem servidor SMTP: o e-mail vai para o log."""

    async def send(self, message: OutgoingEmail) -> None:
        log.info(
            "email_console",
            to=message.to,
            subject=message.subject,
            body=message.text,
            attachments=[a.filename for a in message.attachments],
        )


@dataclass
class MemorySender:
    """Testes: guarda as mensagens enviadas."""

    sent: list[OutgoingEmail] = field(default_factory=list)
    fail_with: Exception | None = None

    async def send(self, message: OutgoingEmail) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(message)


def build_sender(settings: Settings) -> EmailSender:
    match settings.email_backend:
        case EmailBackend.SMTP:
            return SmtpSender(settings)
        case EmailBackend.CONSOLE:
            return ConsoleSender()
        case EmailBackend.MEMORY:
            return MemorySender()
