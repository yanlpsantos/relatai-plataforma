"""no archived reports

Arquivar saiu da tela: os relatórios arquivados voltam para as pastas deles (nada some sem que
se veja, e nenhuma pasta fica presa por um relatório invisível). Se o nome já estiver em uso por
outro relatório da organização, ganha “(2)”, “(3)”… O código não colide (já era único na pasta,
contando os arquivados).

Revision ID: 0018
Revises: 0017
Create Date: 2026-10-01 20:00:00
"""

import unicodedata
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME_MAX = 120


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def upgrade() -> None:
    connection = op.get_bind()
    archived = connection.execute(
        sa.text(
            "SELECT id, organization_id, name FROM reports WHERE archived_at IS NOT NULL "
            "ORDER BY archived_at"
        )
    ).all()
    for report_id, organization_id, name in archived:
        taken = set(
            connection.execute(
                sa.text(
                    "SELECT name_key FROM reports "
                    "WHERE organization_id = :org AND archived_at IS NULL"
                ),
                {"org": organization_id},
            ).scalars()
        )
        final, number = name, 2
        while _key(final) in taken:
            suffix = f" ({number})"
            final = name[: NAME_MAX - len(suffix)] + suffix
            number += 1
        connection.execute(
            sa.text(
                "UPDATE reports SET archived_at = NULL, archived_by = NULL, "
                "name = :name, name_key = :key WHERE id = :id"
            ),
            {"name": final, "key": _key(final), "id": report_id},
        )


def downgrade() -> None:
    pass  # quais estavam arquivados não fica guardado
