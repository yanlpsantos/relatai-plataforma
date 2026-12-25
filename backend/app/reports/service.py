"""Rodar relatórios: documento (pré-visualização) ou relatório salvo → relatório pronto.

Os dois caminhos passam pelo mesmo pipeline: conferência contra o catálogo de agora, respostas
às perguntas, consultas, montagem, auditoria. A tela mostra até
`SCREEN_MAX_ROWS` linhas por conjunto (ou o limite do relatório, se menor); os totais contam
tudo. Nas exportações, o teto do formato (PDF até 5.000, Excel até 50.000).
"""

import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import anyio
from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.service import SourceUnavailableError
from app.connectors.session import ConnectorError
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.images.service import ImageService
from app.query_engine.plan import load_plans
from app.query_engine.service import InvalidDefinitionError, QueryService
from app.reports.definition import ReportDefinition
from app.reports.engine import DatasetResult, build_report
from app.reports.excel import exported_blocks, render_excel
from app.reports.library import ReportLibrary
from app.reports.parameters import TIMEZONE, ResolvedParameters, resolve_parameters
from app.reports.pdf import data_uri, image_ids, render_pdf
from app.reports.progress import Tracker
from app.reports.rendered import (
    ChartOut,
    DatasetDebugOut,
    DataTableOut,
    QueryDebugOut,
    RecordSectionOut,
    RenderedReport,
    ReportRefOut,
)
from app.reports.validation import (
    Issue,
    check_definition,
    datasets_in_layout,
    parse_definition,
    summary_only_datasets,
)
from app.users.models import User

# Tela (prévia ou relatório rodado): até 50.000 linhas por conjunto (como o Excel). Nas
# exportações, o teto do formato.
SCREEN_MAX_ROWS = 50_000
ExportKind = Literal["pdf", "excel"]
EXPORT_MAX_ROWS: dict[ExportKind, int] = {"pdf": 5000, "excel": 50_000}
EXTENSIONS: dict[ExportKind, str] = {"pdf": "pdf", "excel": "xlsx"}


class InvalidParametersError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_parameters"
    message = "Algumas respostas às perguntas do relatório têm problemas."


class NothingToExportError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "nothing_to_export"
    message = (
        "Este relatório não tem tabela, ficha nem gráfico: não há registros para levar ao Excel."
    )


@dataclass(frozen=True)
class ExportFile:
    filename: str
    content: bytes
    # Quando o arquivo cortou no limite do formato: registros que vieram e que existiam.
    cut: tuple[int, int] | None
    # Registros que o relatório trouxe (somando tabelas e fichas); 0 = relatório vazio.
    rows: int = 0


class NeedsAdjustmentError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "needs_adjustment"


def _issues(issues: list[Issue]) -> list[dict[str, str]]:
    return [{"path": issue.path, "message": issue.message} for issue in issues]


def _answered(answers: Any) -> list[str]:
    """Só as chaves respondidas, nunca os valores (podem ser um CPF, por exemplo)."""
    if not isinstance(answers, dict):
        return []
    return sorted(key for key, value in answers.items() if value not in (None, "", []))


class ReportService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.user = user
        self.client = client
        self.queries = QueryService(session, settings, user, client)
        self.library = ReportLibrary(session, user, client)
        # Da última execução (para a auditoria).
        self._sources: dict[str, str] = {}
        self._results: dict[str, DatasetResult] = {}

    # --- Pontos de entrada --------------------------------------------------------------------

    async def preview(
        self,
        payload: Any,
        answers: Any,
        *,
        debug: bool = False,
        tracker: Tracker | None = None,
        compact: bool = False,
    ) -> RenderedReport:
        """Documento ainda não salvo (quem cria relatórios, enquanto edita)."""
        if tracker:
            tracker.stage("checking")
        errors, _ = await check_definition(self.session, self.user.organization_id, payload)
        if errors:
            raise InvalidDefinitionError(details=_issues(errors))
        definition = self._parse(payload)
        report = await self._render(
            definition, answers, debug=debug, tracker=tracker, with_values=not compact
        )
        await self._audit("report.previewed", None, report, answers, debug)
        return report

    async def number(self, payload: Any) -> str:
        """O número de uma resposta do Copilot (“quantos ativos temos hoje?”): o total geral da
        conta montada por ele, já formatado. Só a consulta dos totais importa (a lista não vem)."""
        errors, _ = await check_definition(self.session, self.user.organization_id, payload)
        if errors:
            raise InvalidDefinitionError(details=_issues(errors))
        definition = self._parse(payload)
        report = await self._render(definition, None, debug=False, max_rows=1, with_values=False)
        await self._audit(
            "report.previewed", None, report, None, False, extra={"copilot_number": True}
        )
        table = next((block for block in report.body if isinstance(block, DataTableOut)), None)
        if table is None or not table.totals:
            raise NothingToExportError("A conta não tem um total para mostrar.")
        return table.totals[0].cell.text or "nenhum valor (não há registros na conta)"

    async def run(
        self,
        report_id: uuid.UUID,
        answers: Any,
        *,
        version: int | None = None,
        debug: bool = False,
        can_edit: bool = False,
        tracker: Tracker | None = None,
        compact: bool = False,
    ) -> RenderedReport:
        """Relatório salvo (versão atual ou `version`), conferido contra o catálogo de agora.

        `tracker`: andamento para a tela de carregamento (ver `progress.py`); `compact`: sem o
        valor original das células (a tela só usa o texto)."""
        report = await self._saved(
            report_id,
            answers,
            version,
            can_edit,
            debug=debug,
            max_rows=SCREEN_MAX_ROWS,
            tracker=tracker,
            with_values=not compact,
        )
        await self._audit("report.run", report_id, report, answers, debug)
        return report

    async def export(
        self,
        report_id: uuid.UUID,
        answers: Any,
        kind: ExportKind,
        *,
        version: int | None = None,
        can_edit: bool = False,
    ) -> ExportFile:
        """O relatório salvo em PDF ou Excel: até o limite do formato de registros por tabela,
        na hora (sem fila).

        Fica na auditoria (`report.exported`) com o formato, o arquivo, o tamanho, quantos
        registros saíram de quantos e o tempo; uma exportação que falha também fica, com o
        motivo."""
        started = time.perf_counter()
        limit = EXPORT_MAX_ROWS[kind]
        try:
            saved = await self.library.find(report_id)
            report = await self._saved(
                report_id,
                answers,
                version,
                can_edit,
                debug=False,
                max_rows=limit,
                record_fields=kind == "excel",
            )
            title = f"{saved.code:03d} {saved.name}"
            if kind == "pdf":
                images = await self._images(report)
                author = self.user.full_name
                content = await anyio.to_thread.run_sync(render_pdf, report, images, title, author)
                blocks = [
                    b
                    for b in [*report.header, *report.body, *report.footer]
                    if isinstance(b, DataTableOut | RecordSectionOut)
                ]
            else:
                blocks = exported_blocks(report)
                charts = [b for b in report.body if isinstance(b, ChartOut)]
                if not blocks and not charts:
                    raise NothingToExportError()
                content = await anyio.to_thread.run_sync(render_excel, report, title)
        except AppError as exc:
            await self._export_failed(report_id, kind, answers, exc)
            raise
        filename = f"{title}.{EXTENSIONS[kind]}"
        cut = next(((b.shown, b.total) for b in blocks if b.truncated), None)
        await self._audit(
            "report.exported",
            report_id,
            report,
            answers,
            False,
            extra={
                "format": kind,
                "file": filename,
                "size_bytes": len(content),
                "row_limit": limit,
                "truncated": cut is not None,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            },
        )
        return ExportFile(filename, content, cut, sum(b.total for b in blocks))

    async def _export_failed(
        self, report_id: uuid.UUID, kind: ExportKind, answers: Any, error: AppError
    ) -> None:
        await record_event(
            self.session,
            action="report.exported",
            outcome=AuditOutcome.FAILURE,
            organization_id=self.user.organization_id,
            actor_user_id=self.user.id,
            resource_type="report",
            resource_id=str(report_id),
            client=self.client,
            details={"format": kind, "reason": error.code, "answered": _answered(answers)},
        )
        await self.session.commit()

    async def _saved(
        self,
        report_id: uuid.UUID,
        answers: Any,
        version: int | None,
        can_edit: bool,
        *,
        debug: bool,
        max_rows: int,
        record_fields: bool = False,
        tracker: Tracker | None = None,
        with_values: bool = True,
    ) -> RenderedReport:
        if tracker:
            tracker.stage("checking")
        saved = await self.library.find(report_id)
        stored = await self.library.find_version(saved, version or saved.current_version)
        errors, _ = await check_definition(
            self.session, self.user.organization_id, stored.definition
        )
        if errors:
            first = errors[0].message
            more = f" (e mais {len(errors) - 1})" if len(errors) > 1 else ""
            advice = (
                "Abra o relatório para corrigir."
                if can_edit
                else "Peça a quem edita os relatórios."
            )
            raise NeedsAdjustmentError(
                f"Este relatório precisa de ajustes antes de rodar: {first}{more} {advice}",
                details=_issues(errors),
            )
        definition = self._parse(stored.definition)
        report = await self._render(
            definition,
            answers,
            debug=debug,
            max_rows=max_rows,
            record_fields=record_fields,
            tracker=tracker,
            with_values=with_values,
        )
        report.report = ReportRefOut(id=str(saved.id), name=saved.name, version=stored.number)
        return report

    async def _images(self, report: RenderedReport) -> dict[str, str]:
        """As imagens do relatório embutidas no PDF (uma que sumiu sai como “indisponível”)."""
        found: dict[str, str] = {}
        images = ImageService(self.session, self.user, self.client)
        for image_id in image_ids(report):
            try:
                content_type, data = await images.content(uuid.UUID(image_id))
            except (NotFoundError, ValueError):
                continue
            found[image_id] = data_uri(content_type, data)
        return found

    async def questions(
        self, report_id: uuid.UUID, version: int | None = None
    ) -> tuple[ReportDefinition, ResolvedParameters]:
        """Perguntas do relatório salvo com os padrões de hoje (nada é consultado no banco)."""
        saved = await self.library.find(report_id)
        stored = await self.library.find_version(saved, version or saved.current_version)
        definition = self._parse(stored.definition)
        return definition, resolve_parameters(definition, {})

    # --- Pipeline -----------------------------------------------------------------------------

    @staticmethod
    def _parse(payload: Any) -> ReportDefinition:
        definition, structure = parse_definition(payload)
        if definition is None:
            raise InvalidDefinitionError(details=_issues(structure))
        return definition

    async def _render(
        self,
        definition: ReportDefinition,
        answers: Any,
        *,
        debug: bool,
        max_rows: int | None = None,
        record_fields: bool = False,
        tracker: Tracker | None = None,
        with_values: bool = True,
    ) -> RenderedReport:
        """`max_rows`: linhas por conjunto (sem valor, o da tela); `record_fields`: os campos
        das fichas como células (Excel); `tracker`: andamento (tela de carregamento)."""
        max_rows = max_rows or SCREEN_MAX_ROWS
        resolved = resolve_parameters(definition, answers)
        if resolved.errors:
            raise InvalidParametersError(details=_issues(resolved.errors))

        used = datasets_in_layout(definition)
        totals_only = summary_only_datasets(definition)
        self._sources = {}
        results: dict[str, DatasetResult] = {}
        debug_out: list[DatasetDebugOut] = []
        plans = [
            plan
            for plan in await load_plans(self.session, self.user.organization_id, definition)
            if plan.dataset.key in used
        ]
        for index, plan in enumerate(plans):
            if tracker:
                tracker.start_dataset(index, len(plans))
            try:
                compiled, rows = await self.queries.run(
                    plan,
                    resolved.values,
                    # Só totais por grupo: as linhas não aparecem (as consultas de totais, sim).
                    max_rows=1 if plan.dataset.key in totals_only else max_rows,
                    progress=tracker.for_thread() if tracker else None,
                    watch=tracker.watch if tracker else None,
                )
            except ConnectorError as exc:
                raise SourceUnavailableError(
                    exc.message,
                    details={
                        "category": exc.category.value,
                        "detail": exc.detail,
                        "data_source": plan.data_source.name,
                    },
                ) from exc
            results[plan.dataset.key] = DatasetResult(compiled, rows)
            if debug:
                dialect, queries = self.queries.describe(plan, compiled, rows)
                debug_out.append(
                    DatasetDebugOut(
                        dataset=plan.dataset.key,
                        data_source=plan.data_source.name,
                        dialect=dialect,
                        queries=[
                            QueryDebugOut(
                                kind=query.kind,
                                sql=query.sql,
                                params=[{"name": n, "value": v} for n, v in query.params],
                                duration_ms=query.duration_ms,
                            )
                            for query in queries
                        ],
                        rows_fetched=len(rows.rows),
                        total_rows=rows.total_rows,
                        truncated=rows.truncated,
                        row_limit=compiled.limit,
                    )
                )
            self._sources[plan.dataset.key] = plan.data_source.name

        if tracker:
            tracker.stage("building")
        report = build_report(
            definition,
            results,
            resolved.values,
            datetime.now(TIMEZONE),
            record_fields=record_fields,
            with_values=with_values,
        )
        report.debug = debug_out if debug else None
        self._results = results
        return report

    async def _audit(
        self,
        action: str,
        report_id: uuid.UUID | None,
        report: RenderedReport,
        answers: Any,
        debug: bool,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        # Mostra dados pessoais de colaboradores: fica registrado quem viu o quê (LGPD).
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.user.organization_id,
            actor_user_id=self.user.id,
            resource_type="report" if report_id else "data_source",
            resource_id=str(report_id) if report_id else None,
            client=self.client,
            details={
                **(
                    {"name": report.report.name, "version": report.report.version}
                    if report.report
                    else {}
                ),
                "data_sources": sorted(set(self._sources.values())),
                "datasets": {
                    key: {"shown": len(r.rows.rows), "total": r.rows.total_rows}
                    for key, r in self._results.items()
                },
                "answered": _answered(answers),
                "debug": debug,
                **(extra or {}),
            },
        )
        await self.session.commit()
