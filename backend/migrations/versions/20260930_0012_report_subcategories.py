"""report subcategories

Subcategorias (um nível abaixo das categorias). O nome passa a ser único entre as irmãs. As
organizações que já existem ganham as subcategorias sugeridas de “Colaborador”.

Revision ID: 0012
Revises: 0011
Create Date: 2026-09-30 20:00:00
"""

import unicodedata
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# O mesmo de app/reports/categories.py (a migração não importa o código da aplicação).
DEFAULTS = {"Colaborador": ["Documentos", "Históricos", "Salários", "Rescisão", "Férias"]}


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def upgrade() -> None:
    op.add_column("report_categories", sa.Column("parent_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_report_categories_parent_id_report_categories"),
        "report_categories",
        "report_categories",
        ["parent_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_report_categories_parent_id"), "report_categories", ["parent_id"], unique=False
    )
    op.drop_constraint(
        op.f("uq_report_categories_organization_id_name_key"), "report_categories", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_report_categories_organization_id_parent_id_name_key"),
        "report_categories",
        ["organization_id", "parent_id", "name_key"],
        postgresql_nulls_not_distinct=True,
    )

    connection = op.get_bind()
    table = sa.table(
        "report_categories",
        sa.column("id", sa.Uuid()),
        sa.column("organization_id", sa.Uuid()),
        sa.column("parent_id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("name_key", sa.String()),
        sa.column("position", sa.Integer()),
    )
    for parent, children in DEFAULTS.items():
        rows = connection.execute(
            sa.select(table.c.id, table.c.organization_id).where(
                table.c.parent_id.is_(None), table.c.name_key == _key(parent)
            )
        ).all()
        for parent_id, organization_id in rows:
            op.bulk_insert(
                table,
                [
                    {
                        "id": uuid.uuid4(),
                        "organization_id": organization_id,
                        "parent_id": parent_id,
                        "name": name,
                        "name_key": _key(name),
                        "position": position,
                    }
                    for position, name in enumerate(children)
                ],
            )


def downgrade() -> None:
    op.execute("DELETE FROM report_categories WHERE parent_id IS NOT NULL")
    op.drop_constraint(
        op.f("uq_report_categories_organization_id_parent_id_name_key"),
        "report_categories",
        type_="unique",
    )
    op.create_unique_constraint(
        op.f("uq_report_categories_organization_id_name_key"),
        "report_categories",
        ["organization_id", "name_key"],
    )
    op.drop_index(op.f("ix_report_categories_parent_id"), table_name="report_categories")
    op.drop_constraint(
        op.f("fk_report_categories_parent_id_report_categories"),
        "report_categories",
        type_="foreignkey",
    )
    op.drop_column("report_categories", "parent_id")
