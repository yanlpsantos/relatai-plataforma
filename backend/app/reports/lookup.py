"""Pesquisa de registros para um filtro do relatório (a lupa ao lado do campo).

Quem roda o relatório clica na lupa de uma pergunta (ex.: “Matrícula”) e escolhe registros do
banco em vez de digitar. A pesquisa sai da própria configuração do relatório — nada é fixo para
matrículas ou colaboradores:

- o **campo** é o do filtro que usa a pergunta (`Condition.param`), no banco do relatório;
- se o campo é o **código de uma ligação** (ex.: o departamento do colaborador), a lista vem da
  tabela ligada, com o nome dela ao lado (“10 · Vendas”);
- se é um **código da própria tabela** (número inteiro, ex.: a matrícula), aparece ao lado o campo
  que descreve o registro (o nome do colaborador);
- texto (ex.: a situação) aparece como está.

Só campos liberados no catálogo; consulta somente leitura, com tempo máximo, uma página por vez
(`PAGE`) e a busca como parâmetro SQL. Fica na auditoria (quem, qual campo e quantos registros —
nunca o que foi pesquisado nem os valores).
"""

import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.catalog.naming import full_name, label_key, shown_name
from app.catalog.service import SourceUnavailableError
from app.catalog.values import QUERY_TIMEOUT_SECONDS, VALUE_TYPES, lookup_query
from app.connectors.base import DatabaseConnector
from app.connectors.session import ConnectorError, dialect_for, open_connection
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.datasources.service import DataSourceService, run_connector
from app.query_engine.plan import PlanError, load_plans
from app.reports.definition import (
    Condition,
    Dataset,
    FieldRef,
    FilterGroup,
    ReportDefinition,
)
from app.users.models import User

PAGE = 50
SEARCH_MAX = 100
# Operadores em que escolher registros faz sentido (um valor ou uma lista).
LOOKUP_OPERATORS = {"equals", "not_equals", "in_list"}
# O campo que descreve um registro: nomes primeiro, depois descrições e títulos.
_LABEL_WORDS = (("nome", "name"), ("razao", "descri", "titulo", "title", "apelido"))


class LookupNotAvailableError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "lookup_not_available"


class LookupItem(BaseModel):
    value: str | int
    label: str | None


class LookupOut(BaseModel):
    value_title: str  # o campo pesquisado (“Matrícula”)
    label_title: str | None  # o campo que descreve cada registro (“Nome completo”), se houver
    items: list[LookupItem]
    has_more: bool  # há mais registros depois desta página


def _conditions(group: FilterGroup) -> list[Condition]:
    found: list[Condition] = []
    for item in group.items:
        if isinstance(item, FilterGroup):
            found += _conditions(item)
        elif isinstance(item, Condition):
            found.append(item)
    return found


def lookup_field(definition: ReportDefinition, key: str) -> tuple[Dataset, FieldRef] | None:
    """O campo do banco por trás da pergunta `key` (o do filtro que a usa), se a pergunta pode
    ter a lupa: texto ou número inteiro, num filtro “é igual”, “é diferente” ou “é um destes”
    sobre um campo do catálogo (não um cálculo). Com lista de opções, a lupa mostra só as
    opções — com os dados do cadastro ao lado (o nome)."""
    parameter = next((p for p in definition.data.parameters if p.key == key), None)
    if parameter is None or parameter.type not in VALUE_TYPES:
        return None
    for dataset in definition.data.datasets:
        if dataset.filter is None:
            continue
        for condition in _conditions(dataset.filter):
            if (
                condition.param == key
                and condition.operator in LOOKUP_OPERATORS
                and condition.field is not None
            ):
                return dataset, condition.field
    return None


def _label_column(columns: list[CatalogColumn], value: CatalogColumn) -> CatalogColumn | None:
    """O campo de texto que descreve o registro (o nome, uma descrição), se a tabela tiver."""
    for words in _LABEL_WORDS:
        for column in columns:
            if column.name == value.name or column.logical_type != "text":
                continue
            names = (label_key(shown_name(column)), label_key(column.name))
            if any(name.startswith(words) or any(w in name for w in words) for name in names):
                return column
    return None


def _rows(connector: DatabaseConnector, query: Any) -> list[tuple[Any, ...]]:
    with open_connection(connector) as conn:
        return [tuple(row) for row in conn.execute(query)]


@dataclass(frozen=True)
class _Target:
    table: CatalogTable
    value: CatalogColumn
    label: CatalogColumn | None


class LookupService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.user = user
        self.client = client
        self.sources = DataSourceService(session, settings, user, client)

    async def _columns(self, table: CatalogTable) -> list[CatalogColumn]:
        return list(
            await self.session.scalars(
                select(CatalogColumn)
                .where(
                    CatalogColumn.table_id == table.id,
                    CatalogColumn.removed_at.is_(None),
                    CatalogColumn.enabled.is_(True),
                )
                .order_by(CatalogColumn.position)
            )
        )

    async def _target(
        self, data_source_id: uuid.UUID, schema: str, name: str, column: str
    ) -> _Target:
        """Onde pesquisar: o campo do filtro, ou — se ele é o código de uma ligação — a tabela
        ligada (o código lá e o nome dela)."""
        table = await self.session.scalar(
            select(CatalogTable).where(
                CatalogTable.data_source_id == data_source_id,
                CatalogTable.schema_name == schema,
                CatalogTable.name == name,
                CatalogTable.removed_at.is_(None),
            )
        )
        columns = await self._columns(table) if table is not None and table.enabled else []
        value = next((c for c in columns if c.name == column), None)
        if table is None or value is None:
            raise LookupNotAvailableError(
                "O campo deste filtro não está liberado no catálogo para pesquisa."
            )
        link = await self.session.scalar(
            select(CatalogRelationship)
            .where(
                CatalogRelationship.data_source_id == data_source_id,
                CatalogRelationship.from_table_id == table.id,
                CatalogRelationship.removed_at.is_(None),
                CatalogRelationship.enabled.is_(True),
            )
            .where(CatalogRelationship.from_columns == [column])
        )
        if link is not None and len(link.to_columns) == 1:
            linked = await self.session.get(CatalogTable, link.to_table_id)
            if linked is not None and linked.enabled and linked.removed_at is None:
                linked_columns = await self._columns(linked)
                code = next((c for c in linked_columns if c.name == link.to_columns[0]), None)
                if code is not None and code.logical_type == value.logical_type:
                    return _Target(linked, code, _label_column(linked_columns, code))
        # Texto já se descreve (ex.: a situação); um código numérico ganha o nome ao lado.
        label = _label_column(columns, value) if value.logical_type == "integer" else None
        return _Target(table, value, label)

    async def lookup(
        self, definition: ReportDefinition, key: str, search: str, offset: int
    ) -> LookupOut:
        found = lookup_field(definition, key)
        if found is None:
            if not any(p.key == key for p in definition.data.parameters):
                raise NotFoundError(f"O relatório não tem a pergunta “{key}”.")
            raise LookupNotAvailableError("Esta pergunta não tem pesquisa no banco.")
        dataset, ref = found
        parameter = next(p for p in definition.data.parameters if p.key == key)
        try:
            plans = await load_plans(self.session, self.user.organization_id, definition)
        except PlanError:
            raise LookupNotAvailableError(
                "O relatório precisa de ajustes antes de pesquisar no banco."
            ) from None
        plan = next(p for p in plans if p.dataset.key == dataset.key)
        table_plan = plan.table(ref.table)
        target = await self._target(
            plan.data_source.id, table_plan.schema, table_plan.name, ref.column
        )
        connector = self.sources.connector_for(
            plan.data_source, query_timeout=QUERY_TIMEOUT_SECONDS
        )
        query = lookup_query(
            dialect_for(connector).name,
            target.table.schema_name,
            target.table.name,
            target.value.name,
            target.value.logical_type,
            label=target.label.name if target.label else None,
            search=search[:SEARCH_MAX],
            offset=max(offset, 0),
            limit=PAGE,
            only=[option.value for option in parameter.options] if parameter.options else None,
        )
        try:
            raw = await run_connector(_rows, connector, query)
        except ConnectorError as exc:
            raise SourceUnavailableError(
                exc.message, details={"category": exc.category.value, "detail": exc.detail}
            ) from exc
        items: list[LookupItem] = []
        for row in raw[:PAGE]:
            value = row[0]
            if target.value.logical_type == "integer":
                value = int(value)
            elif not isinstance(value, str) or not value.strip():
                continue  # texto só de espaços não é registro
            label = row[1] if len(row) > 1 else None
            items.append(LookupItem(value=value, label=str(label).strip() if label else None))

        await record_event(
            self.session,
            action="report.lookup",
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.user.organization_id,
            actor_user_id=self.user.id,
            resource_type="catalog_column",
            resource_id=str(target.value.id),
            client=self.client,
            details={
                "data_source": plan.data_source.name,
                "table": full_name(target.table.schema_name, target.table.name),
                "column": target.value.name,
                "parameter": key,
                "searched": bool(search.strip()),
                "offset": offset,
                "count": len(items),
            },
        )
        await self.session.commit()
        return LookupOut(
            value_title=shown_name(target.value),
            label_title=shown_name(target.label) if target.label else None,
            items=items,
            has_more=len(raw) > PAGE,
        )
