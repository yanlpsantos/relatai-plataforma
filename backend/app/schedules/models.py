"""Agendamentos de relatórios: quando rodar, com quais respostas e em que formato.

O robô confere de tempos em tempos os agendamentos vencidos (`next_run_at`), põe um trabalho
`schedule.run` na fila e calcula o próximo horário; os arquivos vão por e-mail para os
destinatários.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, String, Text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

PAUSE_REASON_MAX = 200


class ReportSchedule(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    __tablename__ = "report_schedules"

    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    # Roda em nome de quem criou, com as permissões que a pessoa tiver na hora.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # daily | weekly (dias da semana, 0 = segunda) | monthly (dia do mês; nos meses mais curtos,
    # o último dia). Horário `HH:MM` de Brasília.
    frequency: Mapped[str] = mapped_column(String(16))
    weekdays: Mapped[list[int]] = mapped_column(JSONB, default=list)
    month_day: Mapped[int | None]
    time_of_day: Mapped[str] = mapped_column(String(5))
    formats: Mapped[list[str]] = mapped_column(JSONB)
    # Respostas às perguntas: chave → {"value": …} (fixa) ou {"relative": "previous_month_start"}.
    # Pergunta ausente: vale o padrão do relatório.
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # O e-mail: para quem, assunto e texto (com campos como {relatorio} e {data}).
    recipients: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    subject: Mapped[str] = mapped_column(String(200), default="", server_default="")
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Relatório sem nenhum registro: "send" (manda, com uma frase avisando) ou "skip" (não manda).
    empty_behavior: Mapped[str] = mapped_column(String(8), default="send", server_default="send")
    active: Mapped[bool] = mapped_column(default=True, server_default=true())
    paused_reason: Mapped[str | None] = mapped_column(String(PAUSE_REASON_MAX))
    next_run_at: Mapped[datetime | None] = mapped_column(index=True)
    last_run_at: Mapped[datetime | None]
    last_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL")
    )
