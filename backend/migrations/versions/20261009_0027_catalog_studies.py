"""catalog studies

“Estudar o banco com a IA”. `catalog_studies`: cada estudo (as tabelas escolhidas, o
andamento, o modelo e os tokens usados); `catalog_suggestions`: o que a IA sugeriu (nome e
descrição de tabela ou campo, ou uma ligação), à espera de alguém aprovar. As duas com RLS pela
organização.

Revision ID: 0027
Revises: 0026
Create Date: 2026-10-09 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _organization() -> sa.Column[sa.Uuid]:
    return sa.Column(
        "organization_id",
        sa.Uuid(),
        sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


def _isolate(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} USING (relatai_visible(organization_id)) "
        "WITH CHECK (relatai_visible(organization_id))"
    )


def upgrade() -> None:
    op.create_table(
        "catalog_studies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _organization(),
        sa.Column(
            "data_source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("prefix", sa.String(64)),
        sa.Column("table_ids", postgresql.JSONB(), nullable=False),
        sa.Column("done_count", sa.Integer(), nullable=False),
        sa.Column("suggestion_count", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(80)),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(300)),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')", name="study_status"
        ),
    )
    _isolate("catalog_studies")
    op.create_table(
        "catalog_suggestions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _organization(),
        sa.Column(
            "study_id",
            sa.Uuid(),
            sa.ForeignKey("catalog_studies.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "table_id",
            sa.Uuid(),
            sa.ForeignKey("catalog_tables.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("column_id", sa.Uuid(), sa.ForeignKey("catalog_columns.id", ondelete="CASCADE")),
        sa.Column("label", sa.String(120)),
        sa.Column("description", sa.String(500)),
        sa.Column("link", postgresql.JSONB()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('table', 'column', 'link')", name="suggestion_kind"),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')", name="suggestion_status"
        ),
    )
    _isolate("catalog_suggestions")


def downgrade() -> None:
    op.drop_table("catalog_suggestions")
    op.drop_table("catalog_studies")
