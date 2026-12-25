"""reports always in a folder

Não há mais “Sem categoria”: todo relatório fica numa pasta. Os que estavam sem (inclusive os
arquivados) vão para “Modelos gerais” (criada se a organização não tiver; se ela tiver
subcategorias, para a primeira delas). O código de quem colidir lá vira o próximo livre.

Revision ID: 0016
Revises: 0015
Create Date: 2026-10-01 12:00:00
"""

import unicodedata
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DESTINATION = "Modelos gerais"

categories = sa.table(
    "report_categories",
    sa.column("id", sa.Uuid()),
    sa.column("organization_id", sa.Uuid()),
    sa.column("parent_id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_key", sa.String()),
    sa.column("position", sa.Integer()),
)
reports = sa.table(
    "reports",
    sa.column("id", sa.Uuid()),
    sa.column("organization_id", sa.Uuid()),
    sa.column("category_id", sa.Uuid()),
    sa.column("code", sa.SmallInteger()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def _first_free(used: set[int]) -> int:
    after = max(used, default=0) + 1
    if after <= 999:
        return after
    return next(code for code in range(1, 1000) if code not in used)


def upgrade() -> None:
    connection = op.get_bind()
    organizations = connection.execute(
        sa.select(reports.c.organization_id).where(reports.c.category_id.is_(None)).distinct()
    ).scalars()
    for organization_id in list(organizations):
        folder = _destination(connection, organization_id)
        used = set(
            connection.execute(
                sa.select(reports.c.code).where(reports.c.category_id == folder)
            ).scalars()
        )
        loose = connection.execute(
            sa.select(reports.c.id, reports.c.code)
            .where(reports.c.organization_id == organization_id, reports.c.category_id.is_(None))
            .order_by(reports.c.code, reports.c.created_at)
        ).all()
        for report_id, code in loose:
            new = code if code not in used else _first_free(used)
            used.add(new)
            connection.execute(
                reports.update()
                .where(reports.c.id == report_id)
                .values(category_id=folder, code=new)
            )


def _destination(connection: sa.Connection, organization_id: uuid.UUID) -> uuid.UUID:
    top = connection.execute(
        sa.select(categories.c.id).where(
            categories.c.organization_id == organization_id,
            categories.c.parent_id.is_(None),
            categories.c.name_key == _key(DESTINATION),
        )
    ).scalar()
    if top is None:
        position = connection.execute(
            sa.select(sa.func.coalesce(sa.func.max(categories.c.position), -1) + 1).where(
                categories.c.organization_id == organization_id, categories.c.parent_id.is_(None)
            )
        ).scalar_one()
        top = uuid.uuid4()
        connection.execute(
            categories.insert().values(
                id=top,
                organization_id=organization_id,
                parent_id=None,
                name=DESTINATION,
                name_key=_key(DESTINATION),
                position=position,
            )
        )
        return top
    child = connection.execute(
        sa.select(categories.c.id)
        .where(categories.c.parent_id == top)
        .order_by(categories.c.position)
        .limit(1)
    ).scalar()
    return child or top


def downgrade() -> None:
    # Reorganização de dados: nada a desfazer no esquema.
    pass
