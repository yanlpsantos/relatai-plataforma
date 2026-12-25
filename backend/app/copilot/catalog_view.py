"""O catálogo de uma fonte de dados, em memória, para as operações do Copilot.

Só o que pode entrar num relatório: tabelas e campos ligados (não removidos, não desligados) e as
ligações ativas. As operações usam esta visão para montar junções e saber o tipo e o nome amigável
de cada campo — sem consultar o banco no meio da aplicação (a aplicação é pura e testável).
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.catalog.naming import label_key, shown_name

TableKey = tuple[str, str]  # (schema, tabela)


@dataclass(frozen=True, slots=True)
class ColumnInfo:
    name: str
    label: str
    logical_type: str
    description: str | None = None
    primary_key: bool = False


@dataclass(frozen=True, slots=True)
class TableInfo:
    schema: str
    name: str
    label: str
    columns: dict[str, ColumnInfo]
    description: str | None = None

    @property
    def key(self) -> TableKey:
        return (self.schema, self.name)

    @property
    def ref(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True, slots=True)
class LinkInfo:
    """Ligação muitos-para-um: de `source` (pelos campos `via`) para `target`."""

    source: TableKey
    via: tuple[str, ...]
    target: TableKey
    name: str
    # Os campos de `target` pareados com `via` (repetem o código: a IA não precisa deles).
    to: tuple[str, ...] = ()


@dataclass
class CatalogView:
    tables: dict[TableKey, TableInfo] = field(default_factory=dict)
    links: list[LinkInfo] = field(default_factory=list)

    def table(self, ref: str | TableKey) -> TableInfo | None:
        if isinstance(ref, str):
            schema, _, name = ref.partition(".")
            return self.tables.get((schema, name)) if name else None
        return self.tables.get(ref)

    def link(self, source: TableKey, via: list[str], target: TableKey) -> LinkInfo | None:
        wanted = sorted(via)
        return next(
            (
                link
                for link in self.links
                if link.source == source and link.target == target and sorted(link.via) == wanted
            ),
            None,
        )

    def links_from(self, source: TableKey) -> list[LinkInfo]:
        return [link for link in self.links if link.source == source]


async def load_catalog_view(
    session: AsyncSession, organization_id: uuid.UUID, data_source_id: uuid.UUID
) -> CatalogView:
    tables = list(
        await session.scalars(
            select(CatalogTable).where(
                CatalogTable.organization_id == organization_id,
                CatalogTable.data_source_id == data_source_id,
                CatalogTable.removed_at.is_(None),
                CatalogTable.enabled.is_(True),
            )
        )
    )
    by_id = {table.id: table for table in tables}
    columns: dict[uuid.UUID, dict[str, ColumnInfo]] = {table.id: {} for table in tables}
    # Todos os campos que existem (inclusive os desligados, que ainda servem às ligações).
    existing: dict[uuid.UUID, set[str]] = {table.id: set() for table in tables}
    if by_id:
        for column in await session.scalars(
            select(CatalogColumn)
            .where(CatalogColumn.table_id.in_(by_id), CatalogColumn.removed_at.is_(None))
            .order_by(CatalogColumn.position)
        ):
            existing[column.table_id].add(column.name)
            if not column.enabled:
                continue
            columns[column.table_id][column.name] = ColumnInfo(
                name=column.name,
                label=shown_name(column),
                logical_type=column.logical_type,
                description=column.description,
                primary_key=column.primary_key,
            )
    view = CatalogView(
        tables={
            (table.schema_name, table.name): TableInfo(
                schema=table.schema_name,
                name=table.name,
                label=shown_name(table),
                columns=columns[table.id],
                description=table.description,
            )
            for table in tables
        }
    )
    for rel in await session.scalars(
        select(CatalogRelationship).where(
            CatalogRelationship.organization_id == organization_id,
            CatalogRelationship.data_source_id == data_source_id,
            CatalogRelationship.removed_at.is_(None),
            CatalogRelationship.enabled.is_(True),
        )
    ):
        origin, target = by_id.get(rel.from_table_id), by_id.get(rel.to_table_id)
        if origin is None or target is None:
            continue
        origin_columns, target_columns = existing[origin.id], existing[target.id]
        # Ligação quebrada (algum campo não existe mais) não serve.
        if not all(name in origin_columns for name in rel.from_columns):
            continue
        if not all(name in target_columns for name in rel.to_columns):
            continue
        view.links.append(
            LinkInfo(
                source=(origin.schema_name, origin.name),
                via=tuple(rel.from_columns),
                target=(target.schema_name, target.name),
                name=rel.name or shown_name(target),
                to=tuple(rel.to_columns),
            )
        )
    return view


_SHOWN_WORDS = ("nome", "descricao", "titulo", "razao social", "apelido")


def shown_column(table: TableInfo, skip: tuple[str, ...] = ()) -> str | None:
    """O campo que mostra o registro para uma pessoa: nome, descrição ou título (senão, o
    primeiro texto); `skip`: os campos que só repetem o código de uma ligação."""
    texts = [c for c in table.columns.values() if c.name not in skip and c.logical_type == "text"]
    for word in _SHOWN_WORDS:  # nesta ordem: “Nome fantasia” antes de “Razão social”
        for column in texts:
            if label_key(column.label).startswith(word):
                return column.name
    return texts[0].name if texts else None
