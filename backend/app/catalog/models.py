"""Catálogo: a estrutura descoberta nos bancos dos clientes (só metadados, nunca dados).

Tabelas e colunas que somem do banco não são apagadas: ficam marcadas (`removed_at`), para que
relatórios e nomes amigáveis não se percam sem aviso.

Nome amigável e descrição nascem do comentário do banco (`names_from_comment`). Depois que uma
pessoa edita (`edited_at`), a redescoberta não mexe mais neles.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, String, UniqueConstraint, false, func, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

LABEL_MAX = 120
DESCRIPTION_MAX = 500
# Comentário curto vira nome amigável; longo vira descrição (o nome fica o técnico).
LABEL_FROM_COMMENT_MAX = 60


def names_from_comment(comment: str | None) -> tuple[str | None, str | None]:
    """(nome amigável, descrição) sugeridos a partir do comentário do banco."""
    if not comment:
        return None, None
    if len(comment) <= LABEL_FROM_COMMENT_MAX:
        return comment.rstrip(" .") or None, None
    return None, comment


class CuratedMixin:
    """O que a pessoa ajusta no catálogo por cima do que veio do banco."""

    label: Mapped[str | None] = mapped_column(String(LABEL_MAX))
    description: Mapped[str | None] = mapped_column(String(DESCRIPTION_MAX))
    # "Usar nos relatórios": o que estiver desligado não aparece para quem monta relatórios.
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    edited_at: Mapped[datetime | None]
    # Nome e descrição vieram de uma sugestão da IA aprovada por alguém.
    from_ai: Mapped[bool] = mapped_column(default=False, server_default=false())


class DiscoveryStatus(StrEnum):
    OK = "ok"
    ERROR = "error"


class CatalogDiscovery(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    """Uma execução da descoberta: quem, quando, o que foi lido e o que mudou."""

    __tablename__ = "catalog_discoveries"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012  (created_at vem do banco)

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), index=True
    )
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(String(16))
    schemas: Mapped[list[str]] = mapped_column(JSONB)
    include_views: Mapped[bool]
    table_count: Mapped[int] = mapped_column(default=0)
    view_count: Mapped[int] = mapped_column(default=0)
    column_count: Mapped[int] = mapped_column(default=0)
    duration_ms: Mapped[int | None]
    error_category: Mapped[str | None] = mapped_column(String(32))
    error_message: Mapped[str | None] = mapped_column(String(300))
    error_detail: Mapped[str | None] = mapped_column(String(300))
    # Diferenças em relação à descoberta anterior (None na primeira).
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class CatalogTable(
    UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, CuratedMixin, Base
):
    __tablename__ = "catalog_tables"
    __table_args__ = (UniqueConstraint("data_source_id", "schema_name", "name"),)

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), index=True
    )
    schema_name: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(8))  # "table" | "view"
    comment: Mapped[str | None] = mapped_column(String(500))
    removed_at: Mapped[datetime | None]


class CatalogColumn(UUIDPrimaryKeyMixin, OrganizationScopedMixin, CuratedMixin, Base):
    __tablename__ = "catalog_columns"
    __table_args__ = (UniqueConstraint("table_id", "name"),)

    table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_tables.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    position: Mapped[int]
    data_type: Mapped[str] = mapped_column(String(120))
    logical_type: Mapped[str] = mapped_column(String(16))
    nullable: Mapped[bool]
    primary_key: Mapped[bool]
    comment: Mapped[str | None] = mapped_column(String(500))
    removed_at: Mapped[datetime | None]


class CatalogForeignKey(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    """Ligação declarada no banco (FK). Refeita a cada descoberta."""

    __tablename__ = "catalog_foreign_keys"

    table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_tables.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str | None] = mapped_column(String(128))
    columns: Mapped[list[str]] = mapped_column(JSONB)
    referred_schema: Mapped[str] = mapped_column(String(128))
    referred_table: Mapped[str] = mapped_column(String(128))
    referred_columns: Mapped[list[str]] = mapped_column(JSONB)


class RelationshipOrigin(StrEnum):
    DECLARED = "declared"  # veio de uma FK do banco (sincronizada a cada descoberta)
    MANUAL = "manual"  # criada por uma pessoa
    AI = "ai"  # sugerida pela IA e aprovada por uma pessoa


class CatalogRelationship(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    """Ligação entre duas tabelas do catálogo (muitos-para-um).

    Cada linha de `from_table` aponta para uma linha de `to_table` quando os campos pareados
    (`from_columns[i]` = `to_columns[i]`) são iguais. Pode usar mais de um par (chave composta,
    comum em ERPs).
    """

    __tablename__ = "catalog_relationships"

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), index=True
    )
    from_table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_tables.id", ondelete="CASCADE"), index=True
    )
    to_table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_tables.id", ondelete="CASCADE"), index=True
    )
    from_columns: Mapped[list[str]] = mapped_column(JSONB)
    to_columns: Mapped[list[str]] = mapped_column(JSONB)
    origin: Mapped[str] = mapped_column(String(16))
    # Nome dado por uma pessoa; None = nome automático (ver `app.catalog.relationships`).
    name: Mapped[str | None] = mapped_column(String(LABEL_MAX))
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Só para as do banco: a FK sumiu na última descoberta (a marca sai se ela voltar).
    removed_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class StudyStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class CatalogStudy(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    """“Estudar o banco com a IA”: a IA lê só a estrutura (nomes técnicos, tipos,
    chaves) das tabelas sem nome amigável e sugere nomes, descrições e ligações. Roda no robô;
    as sugestões só valem depois que alguém aprova."""

    __tablename__ = "catalog_studies"
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(16))
    # Só as tabelas cujo nome técnico começa com isto (ex.: "ben_"); None = todas sem nome.
    prefix: Mapped[str | None] = mapped_column(String(64))
    # As tabelas escolhidas ao começar (ids) e quantas já foram lidas pela IA.
    table_ids: Mapped[list[str]] = mapped_column(JSONB)
    done_count: Mapped[int] = mapped_column(default=0)
    suggestion_count: Mapped[int] = mapped_column(default=0)
    model: Mapped[str | None] = mapped_column(String(80))
    tokens: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(String(300))


class SuggestionKind(StrEnum):
    TABLE = "table"
    COLUMN = "column"
    LINK = "link"


class SuggestionStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class CatalogSuggestion(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    """Uma sugestão da IA: nome e descrição de uma tabela ou campo, ou uma ligação nova."""

    __tablename__ = "catalog_suggestions"

    study_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_studies.id", ondelete="CASCADE"), index=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_tables.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))
    column_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("catalog_columns.id", ondelete="CASCADE")
    )
    label: Mapped[str | None] = mapped_column(String(LABEL_MAX))
    description: Mapped[str | None] = mapped_column(String(DESCRIPTION_MAX))
    # Ligação: {"to_table_id", "from_columns", "to_columns", "name"}.
    link: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), default=SuggestionStatus.PENDING.value)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None]
