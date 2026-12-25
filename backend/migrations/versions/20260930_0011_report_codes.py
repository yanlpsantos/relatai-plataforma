"""report codes

Código do relatório (1 a 999, único na organização). Os que já existem recebem códigos em
sequência pela data de criação (001, 002…).

Revision ID: 0011
Revises: 0010
Create Date: 2026-09-30 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("code", sa.SmallInteger(), nullable=True))
    op.execute(
        """
        UPDATE reports SET code = numbered.code
        FROM (
            SELECT id, row_number() OVER (
                PARTITION BY organization_id ORDER BY created_at, id
            ) AS code
            FROM reports
        ) AS numbered
        WHERE reports.id = numbered.id
        """
    )
    op.alter_column("reports", "code", nullable=False)
    op.create_unique_constraint(
        op.f("uq_reports_organization_id_code"), "reports", ["organization_id", "code"]
    )
    op.create_check_constraint(op.f("ck_reports_code_range"), "reports", "code BETWEEN 1 AND 999")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_reports_code_range"), "reports", type_="check")
    op.drop_constraint(op.f("uq_reports_organization_id_code"), "reports", type_="unique")
    op.drop_column("reports", "code")
