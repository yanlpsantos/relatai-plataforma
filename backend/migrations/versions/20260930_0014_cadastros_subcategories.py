"""cadastros subcategories

Subcategorias sugeridas de “Cadastros” (empresas, cargos, departamentos…) para as organizações que
já existem, pela mesma regra da 0013: cria as que faltam; uma categoria do primeiro nível com o
mesmo nome vira subcategoria (levando os relatórios) ou é juntada à que já existe; as criadas pela
organização ficam depois das sugeridas.

Revision ID: 0014
Revises: 0013
Create Date: 2026-09-30 23:00:00
"""

import unicodedata
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# O mesmo de app/reports/categories.py (a migração não importa o código da aplicação).
GROUPS = {
    "Cadastros": [
        "Empresas e filiais",
        "Cargos",
        "Departamentos e centros de custo",
        "Sindicatos",
        "Escalas e horários",
        "Eventos (verbas)",
        "Bancos e agências",
    ],
}

categories = sa.table(
    "report_categories",
    sa.column("id", sa.Uuid()),
    sa.column("organization_id", sa.Uuid()),
    sa.column("parent_id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_key", sa.String()),
    sa.column("position", sa.Integer()),
)
reports = sa.table("reports", sa.column("category_id", sa.Uuid()))


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def upgrade() -> None:
    connection = op.get_bind()
    organizations = connection.execute(sa.select(categories.c.organization_id).distinct()).scalars()
    for organization_id in list(organizations):
        _regroup(connection, organization_id)


def _regroup(connection: sa.Connection, organization_id: uuid.UUID) -> None:
    def rows() -> list[sa.Row]:
        return list(
            connection.execute(
                sa.select(categories.c.id, categories.c.parent_id, categories.c.name_key).where(
                    categories.c.organization_id == organization_id
                )
            )
        )

    for parent_name, children in GROUPS.items():
        current = rows()
        parent = next(
            (r.id for r in current if r.parent_id is None and r.name_key == _key(parent_name)),
            None,
        )
        if parent is None:  # a organização removeu ou renomeou a categoria-mãe
            continue
        with_children = {r.parent_id for r in current if r.parent_id is not None}
        for position, name in enumerate(children):
            current = rows()
            top = next(
                (r.id for r in current if r.parent_id is None and r.name_key == _key(name)), None
            )
            sub = next(
                (r.id for r in current if r.parent_id == parent and r.name_key == _key(name)),
                None,
            )
            if top is not None and top in with_children:
                top = None  # já tem subcategorias próprias: fica no primeiro nível
            if top is not None and sub is not None:
                connection.execute(
                    reports.update().where(reports.c.category_id == top).values(category_id=sub)
                )
                connection.execute(categories.delete().where(categories.c.id == top))
            elif top is not None:
                connection.execute(
                    categories.update()
                    .where(categories.c.id == top)
                    .values(parent_id=parent, position=position)
                )
                sub = top
            elif sub is None:
                sub = uuid.uuid4()
                connection.execute(
                    categories.insert().values(
                        id=sub,
                        organization_id=organization_id,
                        parent_id=parent,
                        name=name,
                        name_key=_key(name),
                        position=position,
                    )
                )
            connection.execute(
                categories.update().where(categories.c.id == sub).values(position=position)
            )
        # As subcategorias criadas pela organização ficam depois das sugeridas.
        extra = connection.execute(
            sa.select(categories.c.id)
            .where(
                categories.c.parent_id == parent,
                categories.c.name_key.not_in([_key(n) for n in children]),
            )
            .order_by(categories.c.position)
        ).scalars()
        for offset, category_id in enumerate(list(extra)):
            connection.execute(
                categories.update()
                .where(categories.c.id == category_id)
                .values(position=len(children) + offset)
            )

    # Primeiro nível renumerado na mesma ordem (sem os buracos de quem virou subcategoria).
    top_level = connection.execute(
        sa.select(categories.c.id)
        .where(categories.c.organization_id == organization_id, categories.c.parent_id.is_(None))
        .order_by(categories.c.position, categories.c.name_key)
    ).scalars()
    for position, category_id in enumerate(list(top_level)):
        connection.execute(
            categories.update().where(categories.c.id == category_id).values(position=position)
        )


def downgrade() -> None:
    # Reorganização de dados: voltar a versão do esquema não desfaz as pastas (nada se perde).
    pass
