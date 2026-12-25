"""Conversas com o Copilot, as mensagens e as propostas (ver docs/AI_ARCHITECTURE.md).

Uma conversa é de uma pessoa sobre um relatório (ou sobre um rascunho ainda não salvo, sem
`report_id`). Cada pedido gera uma mensagem da pessoa e uma do Copilot; quando o Copilot propõe
mudanças, a proposta guarda as operações, os resumos, o documento resultante e a versão em que
se baseou. Aplicar cria uma versão nova do relatório (`source=copilot`); desfazer restaura a
versão anterior (outra versão nova) — o histórico nunca é reescrito.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

MESSAGE_MAX = 4000


class ProposalStatus(StrEnum):
    PENDING = "pending"  # esperando a pessoa decidir
    APPLIED = "applied"
    REJECTED = "rejected"
    UNDONE = "undone"  # aplicada e depois desfeita
    EXPIRED = "expired"  # outra proposta veio depois, ou passou do prazo


class CopilotConversation(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    __tablename__ = "copilot_conversations"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )


class CopilotProposal(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    __tablename__ = "copilot_proposals"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("copilot_conversations.id", ondelete="CASCADE"), index=True
    )
    report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE")
    )
    # A versão do relatório em que a pessoa estava quando pediu (None: rascunho não salvo).
    base_version: Mapped[int | None]
    operations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    summaries: Mapped[list[str]] = mapped_column(JSONB)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default=ProposalStatus.PENDING.value)
    result_version: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    decided_at: Mapped[datetime | None]


class CopilotMessage(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    __tablename__ = "copilot_messages"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("copilot_conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    # Do Copilot: proposal | answer | failed | number.
    kind: Mapped[str | None] = mapped_column(String(16))
    # Resposta com número: {"label", "summaries", "definition"} — a conta, para mostrar o número
    # de novo (rodando outra vez) e a lista de quem entrou nela. O número em si não é guardado.
    number: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("copilot_proposals.id", ondelete="SET NULL")
    )
    provider: Mapped[str | None] = mapped_column(String(60))
    model: Mapped[str | None] = mapped_column(String(120))
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
