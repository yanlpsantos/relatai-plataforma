"""user invitations

Convites: o administrador convida pessoas para a organização. O usuário nasce sem
senha utilizável e com o e-mail não confirmado; aceitar o convite (link do e-mail) define a
senha e confirma o e-mail.

Revision ID: 0021
Revises: 0020
Create Date: 2026-10-07 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("invited_at", sa.DateTime(timezone=True)))
    op.add_column(
        "users",
        sa.Column("invited_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )


def downgrade() -> None:
    op.drop_column("users", "invited_by")
    op.drop_column("users", "invited_at")
