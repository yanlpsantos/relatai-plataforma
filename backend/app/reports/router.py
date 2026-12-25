from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Client,
    DbSession,
    Limiter,
    Principal,
    SettingsDep,
    require_permission,
)
from app.core.errors import AppError, PermissionDeniedError
from app.core.rate_limit import REPORT_LOOKUP_PER_USER, REPORT_PREVIEW_PER_USER
from app.permissions.catalog import Permission
from app.query_engine.service import InvalidDefinitionError, QueryService, json_value
from app.reports.http import IssueOut, read_body, read_json
from app.reports.lookup import SEARCH_MAX, LookupOut, LookupService, lookup_field
from app.reports.parameters import resolve_parameters
from app.reports.progress import Tracker, progress_response, reload_user, wants_progress
from app.reports.rendered import RenderedReport
from app.reports.service import ReportService
from app.reports.validation import check_definition, parse_definition

router = APIRouter(prefix="/reports", tags=["reports"])

Creator = Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))]
Debugger = Annotated[Principal, Depends(require_permission(Permission.QUERY_DEBUG))]
Runner = Annotated[Principal, Depends(require_permission(Permission.REPORT_RUN))]


class ValidationOut(BaseModel):
    valid: bool
    errors: list[IssueOut]
    warnings: list[IssueOut]


@router.post("/validate", response_model=ValidationOut)
async def validate_definition(
    request: Request, principal: Creator, session: DbSession
) -> ValidationOut:
    """Confere um documento de relatório (`ReportDefinition`) contra o catálogo.

    Sempre 200 para um JSON válido: `valid` diz se pode ser salvo/executado, `errors` e
    `warnings` apontam o lugar e o motivo. Não consulta o banco do cliente.
    """
    payload = await read_json(request)
    errors, warnings = await check_definition(session, principal.user.organization_id, payload)
    return ValidationOut(
        valid=not errors,
        errors=[IssueOut(path=i.path, message=i.message) for i in errors],
        warnings=[IssueOut(path=i.path, message=i.message) for i in warnings],
    )


class ParamOut(BaseModel):
    name: str
    value: Any  # None = marcador de parâmetro do relatório (valor informado na hora de rodar)


class QueryOut(BaseModel):
    kind: str  # detail (linhas) | group_totals_<nível> (totais por grupo) | report_totals (geral)
    sql: str
    params: list[ParamOut]


class DatasetSqlOut(BaseModel):
    dataset: str
    data_source: str
    dialect: str
    queries: list[QueryOut]


@router.post("/sql", response_model=list[DatasetSqlOut])
async def generated_sql(
    request: Request,
    principal: Debugger,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> list[DatasetSqlOut]:
    """Modo desenvolvedor: o SQL que o relatório gera em cada banco, sem executar nada.

    Os valores fixos aparecem em `params`; os parâmetros do relatório aparecem como marcadores
    `p_<chave>` com valor `null`. Documento com erros → 422 `invalid_definition` (os mesmos
    erros de `/reports/validate`).
    """
    payload = await read_json(request)
    service = QueryService(session, settings, principal.user, client)
    return [
        DatasetSqlOut(
            dataset=plan.dataset.key,
            data_source=plan.data_source.name,
            dialect=dialect,
            queries=[
                QueryOut(
                    kind=query.kind,
                    sql=query.sql,
                    params=[ParamOut(name=name, value=value) for name, value in query.params],
                )
                for query in queries
            ],
        )
        for plan, dialect, queries in await service.sql(payload)
    ]


def require_debug(principal: Principal, debug: Any) -> bool:
    """Modo desenvolvedor mostra os valores reais das respostas: só com `query:debug`."""
    if debug is True and not principal.has(Permission.QUERY_DEBUG):
        raise PermissionDeniedError("O modo desenvolvedor é só para Administrador e Desenvolvedor.")
    return debug is True


class InvalidRequestError(AppError):
    code = "invalid_request"
    message = (
        "Envie um objeto com “definition” (o relatório) e, se quiser, “values” (as respostas)."
    )


class OptionOut(BaseModel):
    value: str | int
    label: str


class ParameterOut(BaseModel):
    key: str
    label: str
    type: str
    required: bool
    multiple: bool
    options: list[OptionOut] | None
    default: Any  # padrão já calculado para hoje (datas relativas incluídas)
    value: Any  # resposta convertida, ou o padrão quando veio em branco
    # Padrão que acompanha o calendário (ex.: "previous_month_start"), para os agendamentos.
    relative_default: str | None = None
    # Tem a lupa: dá para escolher registros do banco (ver `app.reports.lookup`).
    lookup: bool = False


class ParametersOut(BaseModel):
    valid: bool
    parameters: list[ParameterOut]
    errors: list[IssueOut]


@router.post("/parameters", response_model=ParametersOut)
async def report_parameters(
    request: Request, principal: Runner, session: DbSession
) -> ParametersOut:
    """As perguntas do relatório, com os padrões de hoje, e a conferência das respostas.

    Corpo: `{"definition": {...}, "values": {"chave": valor, ...}}` (`values` é opcional).
    Datas em `AAAA-MM-DD`, números com ponto. Relatório com erros → 422 `invalid_definition`.
    """
    body = await read_json(request)
    if not isinstance(body, dict) or "definition" not in body:
        raise InvalidRequestError
    errors, _ = await check_definition(session, principal.user.organization_id, body["definition"])
    if errors:
        raise InvalidDefinitionError(
            details=[{"path": issue.path, "message": issue.message} for issue in errors]
        )
    definition, _ = parse_definition(body["definition"])
    if definition is None:  # pragma: no cover - conferido acima
        raise InvalidDefinitionError
    resolved = resolve_parameters(definition, body.get("values"))
    return ParametersOut(
        valid=not resolved.errors,
        parameters=[
            ParameterOut(
                key=parameter.key,
                label=parameter.label,
                type=parameter.type,
                required=parameter.required,
                multiple=parameter.multiple,
                options=(
                    [OptionOut(value=o.value, label=o.label) for o in parameter.options]
                    if parameter.options
                    else None
                ),
                default=json_value(resolved.defaults.get(parameter.key)),
                value=json_value(resolved.values.get(parameter.key)),
                lookup=lookup_field(definition, parameter.key) is not None,
            )
            for parameter in definition.data.parameters
        ],
        errors=[IssueOut(path=issue.path, message=issue.message) for issue in resolved.errors],
    )


class LookupIn(BaseModel):
    search: str = Field(default="", max_length=SEARCH_MAX)
    offset: int = Field(default=0, ge=0, le=1_000_000)


class PreviewLookupIn(LookupIn):
    definition: dict[str, Any]
    key: str = Field(min_length=1, max_length=40)


@router.post("/parameters/lookup", response_model=LookupOut)
async def preview_lookup(
    request: Request,
    principal: Creator,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> LookupOut:
    """A lupa de uma pergunta num relatório ainda não salvo (prévia do editor): uma página de
    registros do banco para o campo do filtro, com a busca (`search`) e a posição (`offset`)."""
    await limiter.hit(REPORT_LOOKUP_PER_USER, str(principal.user.id))
    body = await read_body(request, PreviewLookupIn)
    errors, _ = await check_definition(session, principal.user.organization_id, body.definition)
    if errors:
        raise InvalidDefinitionError(
            details=[{"path": issue.path, "message": issue.message} for issue in errors]
        )
    definition, _ = parse_definition(body.definition)
    if definition is None:  # pragma: no cover - conferido acima
        raise InvalidDefinitionError
    service = LookupService(session, settings, principal.user, client)
    return await service.lookup(definition, body.key, body.search, body.offset)


@router.post("/preview", response_model=RenderedReport)
async def preview_report(
    request: Request,
    principal: Creator,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> RenderedReport | Response:
    """Pré-visualização de um relatório ainda não salvo: o relatório pronto, com dados reais.

    Exige `report:create`: montar um documento livre é criar um relatório. Quem só executa
    (Visualizador) roda os relatórios salvos.

    Corpo: `{"definition": {...}, "values": {...}, "debug": false}`. `debug` (modo desenvolvedor)
    exige `query:debug`. Até 1.000 linhas por conjunto de dados (o
    limite do relatório vale nas exportações). Erros: 422 `invalid_definition`,
    `invalid_parameters` (respostas) ou `source_unavailable` (banco do cliente).
    """
    await limiter.hit(REPORT_PREVIEW_PER_USER, str(principal.user.id))
    body = await read_json(request)
    if not isinstance(body, dict) or "definition" not in body:
        raise InvalidRequestError
    debug = require_debug(principal, body.get("debug"))
    if wants_progress(request):
        user_id = principal.user.id

        async def work(own: AsyncSession, tracker: Tracker) -> RenderedReport:
            service = ReportService(own, settings, await reload_user(own, user_id), client)
            return await service.preview(
                body["definition"], body.get("values"), debug=debug, tracker=tracker, compact=True
            )

        return progress_response(request, work)
    service = ReportService(session, settings, principal.user, client)
    return await service.preview(body["definition"], body.get("values"), debug=debug)
