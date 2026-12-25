"""Trabalhos em segundo plano: a fila fica no próprio PostgreSQL.

Um trabalho (`Job`) é um pedido para o robô (`python -m app.jobs.worker`): o que fazer (`kind` +
`payload`), em nome de quem (`created_by`) e quando (`run_after`). O robô pega um por vez com
`FOR UPDATE SKIP LOCKED` (vários robôs não pegam o mesmo), registra o andamento e o resultado.
A fila no banco é durável (nada se perde se o servidor reiniciar), entra na mesma transação de
quem cria o trabalho e segue o isolamento entre organizações (RLS).
"""

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrganizationScopedMixin, UUIDPrimaryKeyMixin

ERROR_MAX = 500


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


class Job(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_pending", "status", "run_after"),)
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012

    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED.value)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Hora real de criação (não a da transação): mantém a ordem entre trabalhos criados juntos.
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC), server_default=func.now()
    )
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    worker_id: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime | None]
    # Sinal de vida enquanto roda: parado há muito tempo = o robô caiu e o trabalho volta à fila.
    heartbeat_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    # Em português, para a tela (sem detalhes internos).
    error: Mapped[str | None] = mapped_column(String(ERROR_MAX))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class WorkerHeartbeat(Base):
    """Cada robô no ar avisa de tempos em tempos (a tela mostra se o robô está ligado)."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    started_at: Mapped[datetime]
    seen_at: Mapped[datetime]
