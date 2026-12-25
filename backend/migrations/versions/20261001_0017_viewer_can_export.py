"""viewer can export

O Visualizador passa a baixar os relatórios que roda (PDF e Excel); continua sem o editor.

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-01 18:00:00
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE_NAMESPACE = uuid.UUID("5b0c1a4e-2f3d-4c6b-9a7e-1d2c3b4a5f60")
VIEWER = uuid.uuid5(_ROLE_NAMESPACE, "system-role:viewer")


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_code) "
            "VALUES (:role, 'report:export') ON CONFLICT DO NOTHING"
        ).bindparams(role=VIEWER)
    )
    op.execute(
        sa.text("UPDATE roles SET description = :text WHERE id = :role").bindparams(
            text="Executa e exporta relatórios autorizados", role=VIEWER
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE role_id = :role AND permission_code = 'report:export'"
        ).bindparams(role=VIEWER)
    )
    op.execute(
        sa.text("UPDATE roles SET description = :text WHERE id = :role").bindparams(
            text="Executa relatórios autorizados", role=VIEWER
        )
    )
