"""Relatórios salvos e as suas versões.

Cada salvamento cria uma versão nova (1, 2, 3…) com o documento completo. Versões são
**imutáveis**: o serviço nunca as altera e um gatilho no banco recusa UPDATE e DELETE (defesa em
profundidade). Restaurar cria uma versão nova igual à antiga; o histórico nunca é reescrito.
Excluir um relatório é arquivar (`archived_at`): some da lista, as versões ficam.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

NAME_MAX = 120
DESCRIPTION_MAX = 500
CODE_MAX = 999  # código do relatório: 1 a 999, mostrado com 3 dígitos (001)
NOTE_MAX = 300


class VersionSource(StrEnum):
    USER = "user"  # salvo por uma pessoa
    RESTORE = "restore"  # cópia de uma versão anterior
    DUPLICATE = "duplicate"  # primeira versão de uma cópia de outro relatório
    COPILOT = "copilot"  # aplicado pelo Copilot, em nome de quem confirmou


CATEGORY_NAME_MAX = 60


class ReportCategory(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    """Pasta de relatórios por tipo (Cadastros, Colaborador…), da organização.

    Dois níveis: categoria e subcategoria (Colaborador › Documentos). Nome único entre as irmãs
    (a mesma categoria-mãe, ou o nível de cima).
    """

    __tablename__ = "report_categories"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "parent_id", "name_key", postgresql_nulls_not_distinct=True
        ),
    )

    # Sem mãe: categoria; com mãe: subcategoria (remover a mãe remove as subcategorias).
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("report_categories.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(CATEGORY_NAME_MAX))
    name_key: Mapped[str] = mapped_column(String(CATEGORY_NAME_MAX))
    position: Mapped[int]  # ordem no menu, entre as irmãs


class Report(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    __tablename__ = "reports"
    __table_args__ = (
        # Nome único entre os relatórios ativos da organização (sem acentos nem maiúsculas).
        Index(
            "uq_reports_active_name",
            "organization_id",
            "name_key",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        # Código único na pasta, inclusive entre os arquivados (desarquivar não repete).
        UniqueConstraint(
            "organization_id", "category_id", "code", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint(f"code BETWEEN 1 AND {CODE_MAX}", name="code_range"),
    )

    code: Mapped[int] = mapped_column(SmallInteger)
    name: Mapped[str] = mapped_column(String(NAME_MAX))
    name_key: Mapped[str] = mapped_column(String(NAME_MAX))
    description: Mapped[str | None] = mapped_column(String(DESCRIPTION_MAX))
    # A pasta: uma subcategoria ou uma categoria sem subcategorias (a API exige; pasta com
    # relatórios não se remove). Não faz parte das versões: mudar de pasta não cria versão.
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("report_categories.id", ondelete="SET NULL"), index=True
    )
    current_version: Mapped[int]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    archived_at: Mapped[datetime | None]
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class ReportVersion(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    __tablename__ = "report_versions"
    __table_args__ = (UniqueConstraint("report_id", "number"),)
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012  (created_at vem do banco)

    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int]
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    schema_version: Mapped[int]
    source: Mapped[str] = mapped_column(String(16))
    restored_from: Mapped[int | None]  # número da versão copiada (restauração)
    note: Mapped[str | None] = mapped_column(String(NOTE_MAX))
    # Problemas no catálogo quando foi salva ("precisa de ajustes"); o catálogo pode mudar
    # depois, então ao abrir o relatório a conferência é refeita.
    problem_count: Mapped[int] = mapped_column(default=0)
    data_source_ids: Mapped[list[str]] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
