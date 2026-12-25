"""Ponto de entrada do motor de consultas: documento conferido → consultas → SQL ou linhas."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from fastapi import status
from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.connectors.session import dialect_for
from app.core.config import Settings
from app.core.errors import AppError
from app.datasources.service import DataSourceService, run_connector
from app.query_engine.compiler import CompiledDataset, compile_dataset
from app.query_engine.execute import DatasetRows, Progress, Watch, run_dataset
from app.query_engine.plan import DatasetPlan, load_plans
from app.reports.validation import check_definition, parse_definition
from app.users.models import User

# O mesmo tempo máximo da descoberta; a prévia tem o seu, por fonte.
QUERY_TIMEOUT_SECONDS = 60


class InvalidDefinitionError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_definition"
    message = "O relatório tem problemas; corrija-os antes de gerar a consulta."


@dataclass(frozen=True)
class RenderedQuery:
    kind: str  # detail | group_totals_<nível> | report_totals
    sql: str
    params: list[tuple[str, Any]]
    duration_ms: float | None = None  # só quando a consulta rodou


def statements(compiled: CompiledDataset) -> list[tuple[str, Select[Any]]]:
    """As consultas de um conjunto, na ordem em que rodam, com o nome de cada uma."""
    return [
        ("detail", compiled.detail),
        *((f"group_totals_{i}", q) for i, q in enumerate(compiled.group_totals, start=1)),
        ("report_totals", compiled.report_totals),
    ]


def json_value(value: Any) -> Any:
    """Valor Python → JSON (datas em ISO, decimais como texto, para não perder precisão)."""
    if isinstance(value, date | datetime | time):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [json_value(item) for item in value]
    return value


def render(statement: Select[Any], plan_dialect: Any) -> tuple[str, list[tuple[str, Any]]]:
    """SQL no dialeto do banco, com os marcadores de parâmetro, e os valores à parte."""
    compiled = statement.compile(dialect=plan_dialect, compile_kwargs={"render_postcompile": True})
    names = list(compiled.positiontup or compiled.params)
    return str(compiled), [(name, json_value(compiled.params.get(name))) for name in names]


class QueryService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.organization_id: uuid.UUID = user.organization_id
        self.sources = DataSourceService(session, settings, user, client)

    async def plans(self, payload: Any) -> list[DatasetPlan]:
        """Confere o documento (mesmas regras de `POST /reports/validate`) e monta os planos."""
        errors, _ = await check_definition(self.session, self.organization_id, payload)
        if errors:
            raise InvalidDefinitionError(
                details=[{"path": issue.path, "message": issue.message} for issue in errors]
            )
        definition, _ = parse_definition(payload)
        assert definition is not None  # noqa: S101 (conferido acima)
        return await load_plans(self.session, self.organization_id, definition)

    def _connector(self, plan: DatasetPlan) -> Any:
        return self.sources.connector_for(plan.data_source, query_timeout=QUERY_TIMEOUT_SECONDS)

    async def sql(self, payload: Any) -> list[tuple[DatasetPlan, str, list[RenderedQuery]]]:
        """SQL de cada conjunto, com parâmetros como marcadores (nada é executado)."""
        result = []
        for plan in await self.plans(payload):
            dialect = dialect_for(self._connector(plan))
            compiled = compile_dataset(plan, dialect.name, None)
            queries = [
                RenderedQuery(kind, *render(statement, dialect))
                for kind, statement in statements(compiled)
            ]
            result.append((plan, dialect.name, queries))
        return result

    async def run(
        self,
        plan: DatasetPlan,
        values: Mapping[str, Any],
        *,
        max_rows: int | None = None,
        progress: Progress | None = None,
        watch: Watch | None = None,
    ) -> tuple[CompiledDataset, DatasetRows]:
        """Compila e roda um conjunto no banco do cliente (somente leitura, com tempo máximo).

        `progress`: andamento, chamado de dentro da thread do conector; `watch`: recebe a conexão
        do driver aberta (para cancelar a consulta)."""
        connector = self._connector(plan)
        compiled = compile_dataset(plan, dialect_for(connector).name, values, max_rows=max_rows)
        return compiled, await run_connector(run_dataset, connector, compiled, progress, watch)

    def describe(
        self, plan: DatasetPlan, compiled: CompiledDataset, rows: DatasetRows
    ) -> tuple[str, list[RenderedQuery]]:
        """Modo desenvolvedor: SQL de cada consulta que rodou, com os valores usados e o tempo."""
        dialect = dialect_for(self._connector(plan))
        return dialect.name, [
            RenderedQuery(kind, *render(statement, dialect), rows.timings.get(kind))
            for kind, statement in statements(compiled)
        ]
