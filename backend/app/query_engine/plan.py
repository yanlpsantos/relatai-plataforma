"""Plano de um conjunto de dados: o que o motor de consultas precisa saber do catálogo.

Carregado de um documento **já conferido** (`app.reports.validation`): aqui não há mensagens para
leigos, só a tradução de referências técnicas para tabelas, colunas, tipos e pares de ligação.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.catalog.naming import shown_name
from app.datasources.models import DataSource
from app.reports.definition import ROOT, Dataset, Parameter, ReportDefinition


class PlanError(Exception):
    """O documento não bate com o catálogo (deveria ter sido barrado na conferência)."""


@dataclass(frozen=True)
class TablePlan:
    schema: str
    name: str
    # Colunas existentes (nome técnico → tipo lógico) e a chave, para desempate na ordenação.
    columns: dict[str, str]
    labels: dict[str, str]
    primary_key: tuple[str, ...]


@dataclass(frozen=True)
class JoinPlan:
    key: str
    source: str
    table: TablePlan
    pairs: tuple[tuple[str, str], ...]  # (campo na origem, campo no destino)


@dataclass(frozen=True)
class DatasetPlan:
    dataset: Dataset
    data_source: DataSource
    root: TablePlan
    joins: tuple[JoinPlan, ...]
    parameters: dict[str, Parameter]

    def table(self, alias: str) -> TablePlan:
        if alias == ROOT:
            return self.root
        for join in self.joins:
            if join.key == alias:
                return join.table
        raise PlanError(f"junção desconhecida: {alias}")

    def column_type(self, alias: str, column: str) -> str:
        try:
            return self.table(alias).columns[column]
        except KeyError as exc:
            raise PlanError(f"campo desconhecido: {alias}.{column}") from exc


async def _table_plan(session: AsyncSession, table: CatalogTable) -> TablePlan:
    columns = [
        column
        for column in await session.scalars(
            select(CatalogColumn)
            .where(CatalogColumn.table_id == table.id, CatalogColumn.removed_at.is_(None))
            .order_by(CatalogColumn.position)
        )
    ]
    return TablePlan(
        schema=table.schema_name,
        name=table.name,
        columns={column.name: column.logical_type for column in columns},
        labels={column.name: shown_name(column) for column in columns},
        primary_key=tuple(column.name for column in columns if column.primary_key),
    )


async def table_plan(session: AsyncSession, table: CatalogTable) -> TablePlan:
    """O plano de uma tabela do catálogo (colunas em uso, tipos, nomes e a chave)."""
    return await _table_plan(session, table)


def _find(tables: dict[tuple[str, str], CatalogTable], schema: str, name: str) -> CatalogTable:
    table = tables.get((schema, name))
    if table is None:
        raise PlanError(f"tabela desconhecida: {schema}.{name}")
    return table


async def load_plans(
    session: AsyncSession, organization_id: uuid.UUID, definition: ReportDefinition
) -> list[DatasetPlan]:
    parameters = {parameter.key: parameter for parameter in definition.data.parameters}
    plans = []
    for dataset in definition.data.datasets:
        source = await session.scalar(
            select(DataSource).where(
                DataSource.id == dataset.source_id,
                DataSource.organization_id == organization_id,
            )
        )
        if source is None:
            raise PlanError("fonte de dados não encontrada")
        tables = {
            (row.schema_name, row.name): row
            for row in await session.scalars(
                select(CatalogTable).where(
                    CatalogTable.data_source_id == source.id, CatalogTable.removed_at.is_(None)
                )
            )
        }
        relationships = list(
            await session.scalars(
                select(CatalogRelationship).where(
                    CatalogRelationship.data_source_id == source.id,
                    CatalogRelationship.removed_at.is_(None),
                    CatalogRelationship.enabled.is_(True),
                )
            )
        )

        root_row = _find(tables, dataset.root.schema_, dataset.root.table)
        rows = {ROOT: root_row}
        joins = []
        for join in dataset.joins:
            origin = rows[join.source]
            target = _find(tables, join.table.schema_, join.table.table)
            rel = next(
                (
                    r
                    for r in relationships
                    if r.from_table_id == origin.id
                    and r.to_table_id == target.id
                    and sorted(r.from_columns) == sorted(join.via)
                ),
                None,
            )
            if rel is None:
                raise PlanError(f"ligação desconhecida: {join.key}")
            rows[join.key] = target
            joins.append(
                JoinPlan(
                    key=join.key,
                    source=join.source,
                    table=await _table_plan(session, target),
                    pairs=tuple(zip(rel.from_columns, rel.to_columns, strict=True)),
                )
            )
        plans.append(
            DatasetPlan(
                dataset=dataset,
                data_source=source,
                root=await _table_plan(session, root_row),
                joins=tuple(joins),
                parameters=parameters,
            )
        )
    return plans
