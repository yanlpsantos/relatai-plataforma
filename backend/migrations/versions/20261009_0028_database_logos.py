"""database logos

A logo da empresa passa a vir do banco do cliente (uma tabela com a imagem), uma por empresa:
`logo_sources` guarda de onde (tabela, campo da imagem, campo da empresa) e `database_logos` as
logos trazidas (cópias em PNG na biblioteca de imagens). As duas com RLS pela organização.

Revision ID: 0028
Revises: 0027
Create Date: 2026-10-09 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _isolate(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} USING (relatai_visible(organization_id)) "
        "WITH CHECK (relatai_visible(organization_id))"
    )


def upgrade() -> None:
    op.create_table(
        "logo_sources",
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "data_source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("schema_name", sa.String(128), nullable=False),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("image_column", sa.String(128), nullable=False),
        sa.Column("key_column", sa.String(128)),
        sa.Column("updated_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("refreshed_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.String(300)),
    )
    _isolate("logo_sources")
    op.create_table(
        "database_logos",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        sa.Column("key_value", sa.String(64), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column(
            "image_id", sa.Uuid(), sa.ForeignKey("images.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "refreshed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "uq_database_logos_key", "database_logos", ["organization_id", "key_value"], unique=True
    )
    _isolate("database_logos")


def downgrade() -> None:
    op.drop_table("database_logos")
    op.drop_table("logo_sources")
