"""Valores que existem num campo do banco do cliente.

Servem para escolher o valor de um filtro (“Situação é igual a …”) e para preencher as opções de
uma pergunta. Só quem cria relatórios, só campos liberados no catálogo, só texto e número
inteiro, até `MAX_VALUES` valores distintos. A consulta é somente leitura, com tempo máximo, e
fica na auditoria (quem, qual campo e quantos valores — nunca os valores).
"""

import unicodedata
import uuid
from collections.abc import Sequence
from typing import Any

from fastapi import status
from pydantic import BaseModel
from sqlalchemy import Column, MetaData, Select, String, Table, bindparam, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.models import CatalogColumn, CatalogTable
from app.catalog.naming import full_name, shown_name
from app.catalog.service import SourceUnavailableError
from app.connectors.base import DatabaseConnector
from app.connectors.session import ConnectorError, dialect_for, open_connection
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.datasources.service import DataSourceService, run_connector
from app.query_engine import dialects
from app.query_engine.compiler import sql_type
from app.users.models import User

MAX_VALUES = 500
VALUE_TYPES = {"text": "texto", "integer": "número inteiro"}
QUERY_TIMEOUT_SECONDS = 30


class ValuesNotAvailableError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "values_not_available"


class FieldValuesOut(BaseModel):
    values: list[str | int]
    # Havia mais valores que o limite: a lista mostra só os primeiros (em ordem).
    truncated: bool


def values_query(
    dialect: str, schema: str, table: str, column: str, kind: str, limit: int
) -> Select[Any]:
    """Valores distintos, sem vazios, em ordem (texto em ordem alfabética brasileira), até
    `limit` (+1 para saber se havia mais). GROUP BY em vez de DISTINCT: com DISTINCT, o banco só
    aceita ordenar pela própria coluna."""
    source = Table(table, MetaData(), Column(column, sql_type(kind)), schema=schema)
    field = source.c[column]
    order = dialects.alphabetical(dialect, field) if kind == "text" else [field]
    return select(field).where(field.is_not(None)).group_by(field).order_by(*order).limit(limit + 1)


def lookup_query(
    dialect: str,
    schema: str,
    table: str,
    column: str,
    kind: str,
    *,
    label: str | None,
    search: str,
    offset: int,
    limit: int,
    only: Sequence[str | int] | None = None,
) -> Select[Any]:
    """Uma página da pesquisa de registros de um filtro (a lupa): o valor do campo e, se houver,
    um nome que o descreve, distintos e em ordem; `search` acha pelo valor ou pelo nome (sem
    diferença de maiúsculas e acentos). O texto pesquisado vai como parâmetro — nunca colado no
    SQL. `only`: só estes valores (a lista de opções da pergunta), também como parâmetros.
    `limit` + 1 linhas, para saber se há mais."""
    columns = [Column(column, sql_type(kind))]
    if label is not None and label != column:
        columns.append(Column(label, sql_type("text")))
    source = Table(table, MetaData(), *columns, schema=schema)
    value = source.c[column]
    shown = source.c[label] if label is not None and label != column else None
    query = select(value, *([shown] if shown is not None else [])).where(value.is_not(None))
    if only is not None:
        query = query.where(value.in_(bindparam("opcoes", list(only), expanding=True)))
    needle = " ".join(search.split())
    if needle:
        plain = dialects.like_pattern(
            dialect, _unaccented(needle).lower(), prefix=True, suffix=True
        )
        pattern = bindparam("busca", plain, type_=String())

        def matches(expr: Any) -> Any:
            return func.lower(dialects.remove_accents(dialect, expr)).like(
                pattern, escape=dialects.LIKE_ESCAPE
            )

        text = value if kind == "text" else dialects.number_text(value)
        query = query.where(or_(matches(text), *([matches(shown)] if shown is not None else [])))
    group = [value, *([shown] if shown is not None else [])]
    order = dialects.alphabetical(dialect, value) if kind == "text" else [value]
    if shown is not None:
        order += dialects.alphabetical(dialect, shown)
    return query.group_by(*group).order_by(*order).offset(offset).limit(limit + 1)


def _unaccented(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)
    )


def _read(connector: DatabaseConnector, query: Select[Any]) -> list[Any]:
    with open_connection(connector) as conn:
        return [row[0] for row in conn.execute(query)]


def _clean(kind: str, raw: list[Any]) -> list[str | int]:
    values: list[str | int] = []
    for value in raw:
        if kind == "integer":
            values.append(int(value))
        elif isinstance(value, str) and value.strip():  # texto só de espaços não é opção
            values.append(value)
    return values


class FieldValuesService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.user = user
        self.client = client
        self.sources = DataSourceService(session, settings, user, client)

    async def values(self, data_source_id: uuid.UUID, column_id: uuid.UUID) -> FieldValuesOut:
        data_source = await self.sources.get(data_source_id)
        found = (
            await self.session.execute(
                select(CatalogColumn, CatalogTable)
                .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
                .where(
                    CatalogColumn.id == column_id,
                    CatalogTable.data_source_id == data_source.id,
                )
            )
        ).first()
        if found is None:
            raise NotFoundError("Campo não encontrado no catálogo.")
        column, table = found
        name = f"{shown_name(column)} ({shown_name(table)})"
        if column.removed_at is not None or table.removed_at is not None:
            raise ValuesNotAvailableError(f"O campo {name} não existe mais no banco.")
        if not column.enabled or not table.enabled:
            raise ValuesNotAvailableError(
                f"O campo {name} está marcado para não ser usado nos relatórios."
            )
        if column.logical_type not in VALUE_TYPES:
            raise ValuesNotAvailableError(
                f"A lista de valores só existe para campos de texto ou número inteiro; {name} "
                "não é um deles."
            )

        connector = self.sources.connector_for(data_source, query_timeout=QUERY_TIMEOUT_SECONDS)
        query = values_query(
            dialect_for(connector).name,
            table.schema_name,
            table.name,
            column.name,
            column.logical_type,
            MAX_VALUES,
        )
        try:
            raw = await run_connector(_read, connector, query)
        except ConnectorError as exc:
            raise SourceUnavailableError(
                exc.message, details={"category": exc.category.value, "detail": exc.detail}
            ) from exc
        values = _clean(column.logical_type, raw)
        truncated = len(raw) > MAX_VALUES
        values = values[:MAX_VALUES]

        await record_event(
            self.session,
            action="catalog.values_read",
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.user.organization_id,
            actor_user_id=self.user.id,
            resource_type="catalog_column",
            resource_id=str(column.id),
            client=self.client,
            details={
                "data_source": data_source.name,
                "table": full_name(table.schema_name, table.name),
                "column": column.name,
                "count": len(values),
                "truncated": truncated,
            },
        )
        await self.session.commit()
        return FieldValuesOut(values=values, truncated=truncated)
