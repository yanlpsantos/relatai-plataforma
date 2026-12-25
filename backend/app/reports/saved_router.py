"""Rotas dos relatórios salvos.

Ler (lista, abrir, histórico, comparar) e rodar exigem `report:run`; criar e duplicar,
`report:create`; salvar, restaurar, renomear (nome, código, descrição) e mover de categoria,
`report:edit`; exportar (PDF e Excel), `report:export`.
"""

import re
import unicodedata
import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Client,
    DbSession,
    Limiter,
    Principal,
    SettingsDep,
    require_permission,
)
from app.core.rate_limit import REPORT_LOOKUP_PER_USER, REPORT_RUN_PER_USER
from app.permissions.catalog import Permission
from app.query_engine.service import json_value
from app.reports.definition import RelativeDate
from app.reports.http import read_body
from app.reports.library import ReportLibrary
from app.reports.lookup import LookupOut, LookupService, lookup_field
from app.reports.progress import Tracker, progress_response, reload_user, wants_progress
from app.reports.rendered import RenderedReport
from app.reports.router import LookupIn, OptionOut, ParameterOut, require_debug
from app.reports.schemas import (
    CompareOut,
    NextCodeOut,
    ReportCreate,
    ReportDetailOut,
    ReportDuplicate,
    ReportRename,
    ReportRestore,
    ReportSave,
    ReportSummaryOut,
    RunRequest,
    VersionOut,
)
from app.reports.service import ExportKind, ReportService

router = APIRouter(prefix="/reports", tags=["reports"])

Reader = Annotated[Principal, Depends(require_permission(Permission.REPORT_RUN))]
Creator = Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))]
Editor = Annotated[Principal, Depends(require_permission(Permission.REPORT_EDIT))]
Exporter = Annotated[Principal, Depends(require_permission(Permission.REPORT_EXPORT))]


def _library(principal: Principal, session: DbSession, client: Client) -> ReportLibrary:
    return ReportLibrary(session, principal.user, client)


@router.get("", response_model=list[ReportSummaryOut])
async def list_reports(
    principal: Reader,
    session: DbSession,
    client: Client,
    category: Annotated[
        uuid.UUID | None,
        Query(description="Só de uma pasta (uma categoria inclui as subcategorias dela)"),
    ] = None,
) -> list[ReportSummaryOut]:
    library = _library(principal, session, client)
    return await library.list_reports(category=category or "all")


@router.post("", response_model=ReportDetailOut, status_code=status.HTTP_201_CREATED)
async def create_report(
    request: Request, principal: Creator, session: DbSession, client: Client
) -> ReportDetailOut:
    """Cria o relatório com a versão 1. Salva mesmo com pendências no catálogo (`errors`)."""
    body = await read_body(request, ReportCreate)
    library = _library(principal, session, client)
    return await library.create(
        body.name,
        body.description,
        body.definition,
        body.note,
        code=body.code,
        category_id=body.category_id,
    )


@router.get("/next-code", response_model=NextCodeOut)
async def next_code(
    principal: Creator,
    session: DbSession,
    client: Client,
    category: Annotated[uuid.UUID, Query(description="A pasta do relatório novo")],
) -> NextCodeOut:
    """O código sugerido para um relatório novo na pasta (o próximo livre dela)."""
    return NextCodeOut(code=await _library(principal, session, client).next_code(category))


@router.get("/{report_id}", response_model=ReportDetailOut)
async def open_report(
    report_id: uuid.UUID,
    principal: Reader,
    session: DbSession,
    client: Client,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> ReportDetailOut:
    """A versão atual (ou `?version=N`), conferida contra o catálogo de agora."""
    return await _library(principal, session, client).open(report_id, version)


@router.patch("/{report_id}", response_model=ReportDetailOut)
async def rename_report(
    report_id: uuid.UUID, request: Request, principal: Editor, session: DbSession, client: Client
) -> ReportDetailOut:
    body = await read_body(request, ReportRename)
    library = _library(principal, session, client)
    return await library.rename(
        report_id,
        body.name,
        body.description,
        body.model_fields_set,
        body.category_id,
        body.code,
    )


@router.post(
    "/{report_id}/versions", response_model=ReportDetailOut, status_code=status.HTTP_201_CREATED
)
async def save_report(
    report_id: uuid.UUID, request: Request, principal: Editor, session: DbSession, client: Client
) -> ReportDetailOut:
    """Nova versão. `base_version` desatualizada → 409 `version_conflict` (nada é sobrescrito).

    Sem nenhuma mudança, nenhuma versão é criada (`saved: false`).
    """
    body = await read_body(request, ReportSave)
    library = _library(principal, session, client)
    return await library.save(report_id, body.definition, body.base_version, body.note)


@router.get("/{report_id}/versions", response_model=list[VersionOut])
async def list_versions(
    report_id: uuid.UUID, principal: Reader, session: DbSession, client: Client
) -> list[VersionOut]:
    return await _library(principal, session, client).versions(report_id)


@router.get("/{report_id}/compare", response_model=CompareOut)
async def compare_versions(
    report_id: uuid.UUID,
    principal: Reader,
    session: DbSession,
    client: Client,
    from_version: Annotated[int, Query(alias="from", ge=1)],
    to_version: Annotated[int, Query(alias="to", ge=1)],
) -> CompareOut:
    """O que mudou da versão `from` para a `to`, em linguagem simples e com os caminhos."""
    library = _library(principal, session, client)
    return await library.compare(report_id, from_version, to_version)


@router.post("/{report_id}/restore", response_model=ReportDetailOut)
async def restore_version(
    report_id: uuid.UUID, request: Request, principal: Editor, session: DbSession, client: Client
) -> ReportDetailOut:
    """Cria uma versão nova igual à `version` pedida; o histórico nunca é reescrito."""
    body = await read_body(request, ReportRestore)
    library = _library(principal, session, client)
    return await library.restore(report_id, body.version, body.base_version, body.note)


@router.post(
    "/{report_id}/duplicate", response_model=ReportDetailOut, status_code=status.HTTP_201_CREATED
)
async def duplicate_report(
    report_id: uuid.UUID, request: Request, principal: Creator, session: DbSession, client: Client
) -> ReportDetailOut:
    """“Salvar como cópia”: outro relatório, começando na versão 1 com o conteúdo atual."""
    body = await read_body(request, ReportDuplicate)
    return await _library(principal, session, client).duplicate(report_id, body.name, body.code)


@router.get("/{report_id}/parameters", response_model=list[ParameterOut])
async def report_questions(
    report_id: uuid.UUID,
    principal: Reader,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> list[ParameterOut]:
    """As perguntas do relatório salvo, com os padrões de hoje (o que a tela pergunta antes)."""
    service = ReportService(session, settings, principal.user, client)
    definition, resolved = await service.questions(report_id, version)
    return [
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
            value=json_value(resolved.defaults.get(parameter.key)),
            relative_default=(
                parameter.default.relative if isinstance(parameter.default, RelativeDate) else None
            ),
            lookup=lookup_field(definition, parameter.key) is not None,
        )
        for parameter in definition.data.parameters
    ]


class SavedLookupIn(LookupIn):
    version: int | None = Field(default=None, ge=1)


@router.post("/{report_id}/parameters/{key}/lookup", response_model=LookupOut)
async def report_lookup(
    report_id: uuid.UUID,
    key: str,
    request: Request,
    principal: Reader,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> LookupOut:
    """A lupa de uma pergunta do relatório salvo: uma página de registros do banco do relatório
    para o campo do filtro (`search` acha pelo valor ou pelo nome; `offset` = a partir de qual).
    Quem pode rodar o relatório pode pesquisar; consulta somente leitura e auditada."""
    await limiter.hit(REPORT_LOOKUP_PER_USER, str(principal.user.id))
    body = await read_body(request, SavedLookupIn)
    reports = ReportService(session, settings, principal.user, client)
    definition, _ = await reports.questions(report_id, body.version)
    service = LookupService(session, settings, principal.user, client)
    return await service.lookup(definition, key, body.search, body.offset)


def _attachment(filename: str) -> str:
    """`Content-Disposition` com o nome em UTF-8 e um nome só ASCII para navegadores antigos."""
    plain = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    plain = re.sub(r"[^A-Za-z0-9 ._()-]", "_", plain).strip() or "relatorio"
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(filename)}"


MEDIA_TYPES: dict[ExportKind, str] = {
    "pdf": "application/pdf",
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@router.post("/{report_id}/export/{kind}", response_class=Response)
async def export_report(
    report_id: uuid.UUID,
    kind: ExportKind,
    request: Request,
    principal: Exporter,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> Response:
    """O relatório salvo em arquivo. Corpo como o de `/run` (sem `debug`).

    - `pdf`: A4, cabeçalho e rodapé em todas as páginas, “Página X de Y”; até 5.000 registros
      por tabela.
    - `excel`: uma aba só, com os nomes das colunas e um registro por linha (a primeira
      tabela, agrupamentos como colunas; sem tabela, os campos da primeira ficha), valores com
      o tipo de verdade; até 50.000 registros.

    Quando corta no limite, `X-Export-Truncated: <vieram>/<existiam>`.
    """
    await limiter.hit(REPORT_RUN_PER_USER, str(principal.user.id))
    body = await read_body(request, RunRequest)
    service = ReportService(session, settings, principal.user, client)
    exported = await service.export(
        report_id,
        body.values,
        kind,
        version=body.version,
        can_edit=principal.has(Permission.REPORT_EDIT),
    )
    headers = {
        "Content-Disposition": _attachment(exported.filename),
        "Cache-Control": "no-store",
    }
    if exported.cut:
        headers["X-Export-Truncated"] = "{}/{}".format(*exported.cut)
    return Response(content=exported.content, media_type=MEDIA_TYPES[kind], headers=headers)


@router.post("/{report_id}/run", response_model=RenderedReport)
async def run_report(
    report_id: uuid.UUID,
    request: Request,
    principal: Reader,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> RenderedReport | Response:
    """Roda o relatório salvo com dados reais: até 1.000 linhas por conjunto na tela.

    Corpo: `{"values": {...}, "version": N, "debug": false}` (tudo opcional). Com pendências no
    catálogo → 422 `needs_adjustment`; respostas com problema → 422 `invalid_parameters`; banco
    fora do ar → 422 `source_unavailable`. `debug` exige `query:debug`.

    Com `Accept: application/x-ndjson`, a resposta vem aos poucos: o andamento e, no fim, o
    relatório (ver `app/reports/progress.py`).
    """
    await limiter.hit(REPORT_RUN_PER_USER, str(principal.user.id))
    body = await read_body(request, RunRequest)
    debug = require_debug(principal, body.debug)
    can_edit = principal.has(Permission.REPORT_EDIT)
    if wants_progress(request):
        user_id = principal.user.id

        async def work(own: AsyncSession, tracker: Tracker) -> RenderedReport:
            service = ReportService(own, settings, await reload_user(own, user_id), client)
            return await service.run(
                report_id,
                body.values,
                version=body.version,
                debug=debug,
                can_edit=can_edit,
                tracker=tracker,
                compact=True,
            )

        return progress_response(request, work)
    service = ReportService(session, settings, principal.user, client)
    return await service.run(
        report_id, body.values, version=body.version, debug=debug, can_edit=can_edit
    )
