"""report code per folder

O código do relatório passa a ser único dentro da pasta (categoria, subcategoria ou “Sem
categoria”), não mais na organização toda. Os códigos atuais não mudam (hoje não se repetem).

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-01 09:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("uq_reports_organization_id_code"), "reports", type_="unique")
    op.create_unique_constraint(
        op.f("uq_reports_organization_id_category_id_code"),
        "reports",
        ["organization_id", "category_id", "code"],
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    # Só volta se os códigos não se repetirem na organização.
    op.drop_constraint(
        op.f("uq_reports_organization_id_category_id_code"), "reports", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_reports_organization_id_code"), "reports", ["organization_id", "code"]
    )
