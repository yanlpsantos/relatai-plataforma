"""catalog from ai

`from_ai` marca o nome amigável e a descrição que vieram de uma sugestão da IA aprovada (editar à
mão tira a marca). As ligações aprovadas têm `origin = 'ai'`.

Revision ID: 0026
Revises: 0025
Create Date: 2026-10-09 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("catalog_tables", "catalog_columns"):
        op.add_column(
            table, sa.Column("from_ai", sa.Boolean(), server_default=sa.false(), nullable=False)
        )


def downgrade() -> None:
    for table in ("catalog_tables", "catalog_columns"):
        op.drop_column(table, "from_ai")
