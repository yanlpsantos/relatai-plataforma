"""logos from database

A logo da empresa não é mais cadastrada nem configurada: o RelatAI acha sozinho a tabela da
logo no banco do relatório quando alguém pede — ao Copilot (“coloque a logo
da empresa no fundo”) ou no editor. Saem `company_logos` (a logo cadastrada) e `logo_sources` (a
configuração); `database_logos` passa a ser por banco de dados: as cópias em PNG das logos de
cada empresa, para os relatórios não irem ao banco a cada página. RLS pela organização.

Revision ID: 0029
Revises: 0028
Create Date: 2026-10-08 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("database_logos")
    op.drop_table("logo_sources")
    op.drop_table("company_logos")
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
        sa.Column(
            "data_source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # De onde veio (schema.tabela.campo), para saber se a tabela da logo mudou.
        sa.Column("origin", sa.String(400), nullable=False),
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
        "uq_database_logos_key", "database_logos", ["data_source_id", "key_value"], unique=True
    )
    op.execute("ALTER TABLE database_logos ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON database_logos USING "
        "(relatai_visible(organization_id)) WITH CHECK (relatai_visible(organization_id))"
    )


def downgrade() -> None:
    raise NotImplementedError("Sem volta: a logo cadastrada e a configuração deixaram de existir.")
