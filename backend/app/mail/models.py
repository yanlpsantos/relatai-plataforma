import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, LargeBinary, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class OutboxStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class EmailOutbox(UUIDPrimaryKeyMixin, Base):
    """Caixa de saída transacional.

    O e-mail é gravado na mesma transação da ação que o originou (ex.: cadastro) e enviado depois
    pelo despachante. Assim nenhum e-mail é perdido se o SMTP estiver fora do ar, e nenhum é
    enviado se a transação for desfeita.

    O corpo (que pode conter links com token) é apagado assim que o envio termina — com sucesso ou
    falha definitiva. Ficam só os metadados.
    """

    __tablename__ = "email_outbox"
    __table_args__ = (Index("ix_email_outbox_pending", "status", "next_attempt_at"),)

    organization_id: Mapped[uuid.UUID | None]
    to_address: Mapped[str] = mapped_column(String(320))
    # Vários destinatários num e-mail só (relatórios agendados); `to_address` é o primeiro.
    recipients: Mapped[list[str] | None] = mapped_column(JSONB)
    template: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(255))
    body_text: Mapped[str | None] = mapped_column(Text)
    body_html: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default=OutboxStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    # clock_timestamp(): horário real da inserção (now() é fixo durante a transação), o que
    # mantém a ordem FIFO entre e-mails criados na mesma transação.
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    sent_at: Mapped[datetime | None]


class EmailAttachment(UUIDPrimaryKeyMixin, Base):
    """Arquivo anexo a um e-mail da caixa de saída; apagado assim que o envio termina."""

    __tablename__ = "email_attachments"

    outbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("email_outbox.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120))
    content: Mapped[bytes] = mapped_column(LargeBinary)
