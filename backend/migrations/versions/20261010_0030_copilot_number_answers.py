"""copilot number answers

Respostas do Copilot com um número (“quantos ativos temos hoje?”): a mensagem guarda a conta
(`number`: o que o número é, como foi contado e o relatório da conta) para mostrar o número de
novo e a lista de quem entrou nela. O número não é guardado: roda de novo quando a pessoa pede.

Revision ID: 0030
Revises: 0029
Create Date: 2026-10-10 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "copilot_messages",
        sa.Column("number", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("copilot_messages", "number")
