"""Relatórios salvos: criar, salvar versões, abrir, histórico, comparar, restaurar, arquivar.

Regras:

- Todo salvamento cria uma versão nova e imutável; salvar sem mudança não cria versão.
- Salva mesmo com problemas no catálogo (o documento precisa estar bem formado): a versão fica
  marcada “precisa de ajustes” e o relatório não roda até ser corrigido.
- Duas pessoas editando: quem salva informa a versão em que se baseou; se outra pessoa salvou
  depois, o salvamento é recusado (sem mistura automática) e a pessoa pode salvar como cópia.
- Excluir é arquivar: some da lista, as versões ficam, um administrador recupera.
- Nome único entre os relatórios ativos da organização (sem acentos nem maiúsculas).
"""

import uuid
from typing import Any, Literal

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import ActorType, AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.naming import label_key
from app.core.errors import AppError, ConflictError, NotFoundError
from app.datasources.models import DataSource
from app.query_engine.service import InvalidDefinitionError
from app.reports.codes import first_free, in_folder, used_codes
from app.reports.diff import summarize, technical
from app.reports.http import issues_out
from app.reports.models import Report, ReportCategory, ReportVersion, VersionSource
from app.reports.parameters import TIMEZONE
from app.reports.schemas import (
    CategoryRef,
    ChangeOut,
    CompareOut,
    ParentRef,
    ReportDetailOut,
    ReportSummaryOut,
    SourceRef,
    TechnicalChangeOut,
    UserRef,
    VersionOut,
)
from app.reports.validation import Issue, check_definition, parse_definition
from app.users.models import User


class DuplicateReportNameError(ConflictError):
    code = "duplicate_name"


class DuplicateReportCodeError(ConflictError):
    code = "duplicate_code"


class InvalidFolderError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_folder"


class VersionConflictError(ConflictError):
    code = "version_conflict"


def _path(category: CategoryRef | None) -> str | None:
    """“Colaborador › Documentos” (ou só o nome, numa categoria)."""
    if category is None:
        return None
    return f"{category.parent.name} › {category.name}" if category.parent else category.name


class ReportLibrary:
    def __init__(self, session: AsyncSession, user: User, client: ClientInfo) -> None:
        self.session = session
        self.user = user
        self.organization_id = user.organization_id
        self.client = client

    # --- Leitura ------------------------------------------------------------------------------

    async def list_reports(
        self, *, archived: bool = False, category: uuid.UUID | Literal["all"] = "all"
    ) -> list[ReportSummaryOut]:
        """`category`: todas (`"all"`) ou só as de uma pasta (com as subcategorias dela)."""
        query = select(Report, ReportVersion).join(
            ReportVersion,
            (ReportVersion.report_id == Report.id)
            & (ReportVersion.number == Report.current_version),
        )
        query = query.where(
            Report.organization_id == self.organization_id,
            Report.archived_at.is_not(None) if archived else Report.archived_at.is_(None),
        ).order_by(Report.code)
        if category != "all":
            # A categoria inclui os relatórios das subcategorias dela.
            inside = select(ReportCategory.id).where(ReportCategory.parent_id == category)
            query = query.where((Report.category_id == category) | Report.category_id.in_(inside))
        rows = [(report, version) for report, version in await self.session.execute(query)]
        users = await self._users({r.updated_by for r, _ in rows})
        sources = await self._sources({s for _, v in rows for s in v.data_source_ids})
        categories = await self._categories()
        return [
            self._summary(report, version, users, sources, categories) for report, version in rows
        ]

    async def open(
        self, report_id: uuid.UUID, number: int | None = None, *, archived: bool | None = False
    ) -> ReportDetailOut:
        report = await self._get(report_id, archived=archived)
        version = await self._version(report, number or report.current_version)
        errors, warnings = await check_definition(
            self.session, self.organization_id, version.definition
        )
        return await self._detail(report, version, errors, warnings)

    async def versions(self, report_id: uuid.UUID) -> list[VersionOut]:
        report = await self._get(report_id)
        versions = list(
            await self.session.scalars(
                select(ReportVersion)
                .where(ReportVersion.report_id == report.id)
                .order_by(ReportVersion.number.desc())
            )
        )
        users = await self._users({v.created_by for v in versions})
        return [self._version_out(v, users) for v in versions]

    async def compare(self, report_id: uuid.UUID, first: int, second: int) -> CompareOut:
        report = await self._get(report_id)
        before = await self._version(report, first)
        after = await self._version(report, second)
        return CompareOut(
            from_version=first,
            to_version=second,
            summary=[
                ChangeOut(area=c.area, message=c.message)
                for c in summarize(before.definition, after.definition)
            ],
            technical=[
                TechnicalChangeOut(path=c.path, before=c.before, after=c.after)
                for c in technical(before.definition, after.definition)
            ],
        )

    # --- Escrita ------------------------------------------------------------------------------

    async def create(
        self,
        name: str,
        description: str | None,
        payload: dict[str, Any],
        note: str | None,
        *,
        code: int | None = None,
        category_id: uuid.UUID,
        source: VersionSource = VersionSource.USER,
    ) -> ReportDetailOut:
        definition, errors, warnings = await self._check(payload)
        await self._ensure_free_name(name)
        await self._ensure_folder(category_id)
        if code is None:
            code = await self.next_code(category_id)
        else:
            await self._ensure_free_code(code, category_id)
        report = Report(
            id=uuid.uuid4(),
            organization_id=self.organization_id,
            code=code,
            name=name,
            name_key=label_key(name),
            description=description,
            category_id=category_id,
            current_version=1,
            created_by=self.user.id,
            updated_by=self.user.id,
        )
        self.session.add(report)
        await self._flush_name(name)
        version = self._new_version(report, 1, definition, errors, source=source, note=note)
        await self.session.flush()
        await self._audit("report.created", report, {"version": 1, "problems": len(errors)})
        await self.session.commit()
        return await self._detail(report, version, errors, warnings)

    async def save(
        self, report_id: uuid.UUID, payload: dict[str, Any], base_version: int, note: str | None
    ) -> ReportDetailOut:
        report = await self._get(report_id, lock=True)
        definition, errors, warnings = await self._check(payload)
        current = await self._version(report, report.current_version)
        if definition == current.definition:
            detail = await self._detail(report, current, errors, warnings)
            detail.saved = False  # nada mudou: nenhuma versão nova
            return detail
        await self._ensure_base(report, base_version)
        version = await self._append(report, definition, errors, VersionSource.USER, note)
        await self._audit(
            "report.version_saved",
            report,
            {"version": version.number, "problems": len(errors)},
        )
        await self.session.commit()
        detail = await self._detail(report, version, errors, warnings)
        detail.saved = True
        return detail

    async def save_from_copilot(
        self,
        report_id: uuid.UUID,
        payload: dict[str, Any],
        base_version: int,
        note: str,
        proposal_id: uuid.UUID,
    ) -> ReportVersion:
        """Versão nova com a proposta aplicada (`source=copilot`), feita em nome da pessoa.

        Não confirma a transação: quem chama atualiza a proposta junto e confirma.
        """
        report = await self._get(report_id, lock=True)
        definition, errors, _warnings = await self._check(payload)
        await self._ensure_base(report, base_version)
        version = await self._append(report, definition, errors, VersionSource.COPILOT, note)
        await self._audit(
            "report.version_saved",
            report,
            {"version": version.number, "problems": len(errors), "proposal_id": str(proposal_id)},
            actor_type=ActorType.COPILOT,
        )
        return version

    async def restore(
        self, report_id: uuid.UUID, number: int, base_version: int, note: str | None
    ) -> ReportDetailOut:
        report = await self._get(report_id, lock=True)
        old = await self._version(report, number)
        await self._ensure_base(report, base_version)
        errors, warnings = await check_definition(
            self.session, self.organization_id, old.definition
        )
        version = await self._append(
            report, old.definition, errors, VersionSource.RESTORE, note, restored_from=number
        )
        await self._audit(
            "report.restored", report, {"version": version.number, "restored_from": number}
        )
        await self.session.commit()
        detail = await self._detail(report, version, errors, warnings)
        detail.saved = True
        return detail

    async def rename(
        self,
        report_id: uuid.UUID,
        name: str | None,
        description: str | None,
        fields: set[str],
        category_id: uuid.UUID | None = None,
        code: int | None = None,
        *,
        archived: bool = False,
    ) -> ReportDetailOut:
        """`archived`: também um arquivado (para mudá-lo de pasta, por quem vê os arquivados)."""
        report = await self._get(report_id, lock=True, archived=None if archived else False)
        moving = "category_id" in fields and category_id != report.category_id
        wanted = code if "code" in fields and code is not None else report.code
        if moving:
            if category_id is None:
                raise InvalidFolderError("Escolha a pasta do relatório (todo relatório fica numa).")
            await self._ensure_folder(category_id)
            if wanted != report.code:
                await self._ensure_free_code(wanted, category_id, report.id)
            elif wanted in await used_codes(self.session, self.organization_id, category_id):
                # O código já existe na pasta de destino: vai com o próximo livre de lá.
                wanted = await self.next_code(category_id)
            await self._move(report, category_id, wanted)
        changed: dict[str, Any] = {}
        if not moving and wanted != report.code:
            await self._ensure_free_code(wanted, report.category_id, report.id)
            changed["code"] = {"before": report.code, "after": wanted}
            report.code = wanted
        if "name" in fields and name and name != report.name:
            if label_key(name) != report.name_key:
                await self._ensure_free_name(name)
            changed["name"] = {"before": report.name, "after": name}
            report.name, report.name_key = name, label_key(name)
        if "description" in fields and description != report.description:
            changed["description"] = True
            report.description = description
        if changed:
            report.updated_by = self.user.id
            await self._flush_name(report.name)
            await self._audit("report.renamed", report, changed)
            await self.session.commit()
        return await self.open(report.id, archived=None)

    async def duplicate(
        self, report_id: uuid.UUID, name: str, code: int | None = None
    ) -> ReportDetailOut:
        report = await self._get(report_id)
        version = await self._version(report, report.current_version)
        if report.category_id is None:
            raise InvalidFolderError("Mova o relatório para uma pasta antes de copiar.")
        copy = await self.create(
            name,
            report.description,
            version.definition,
            f"Cópia de “{report.name}” (versão {version.number})",
            code=code,
            category_id=report.category_id,
            source=VersionSource.DUPLICATE,
        )
        await self._audit(
            "report.duplicated", report, {"copy": str(copy.id), "version": version.number}
        )
        await self.session.commit()
        return copy

    async def next_code(self, category_id: uuid.UUID | None) -> int:
        """O próximo código livre na pasta (depois do maior; chegando a 999, o primeiro vago)."""
        return first_free(await used_codes(self.session, self.organization_id, category_id))

    async def find(self, report_id: uuid.UUID) -> Report:
        """Relatório ativo da organização (404 se não existe, é de outra ou está arquivado)."""
        return await self._get(report_id)

    async def find_version(self, report: Report, number: int) -> ReportVersion:
        return await self._version(report, number)

    # --- Auxiliares ---------------------------------------------------------------------------

    async def _check(self, payload: Any) -> tuple[dict[str, Any], list[Issue], list[Issue]]:
        """Documento normalizado + conferência. Mal formado não salva; com pendência, salva."""
        definition, structure = parse_definition(payload)
        if definition is None:
            raise InvalidDefinitionError(
                "O documento do relatório está mal formado; corrija-o antes de salvar.",
                details=[{"path": i.path, "message": i.message} for i in structure],
            )
        normalized = definition.model_dump(mode="json", by_alias=True)
        errors, warnings = await check_definition(self.session, self.organization_id, normalized)
        return normalized, errors, warnings

    async def _get(
        self, report_id: uuid.UUID, *, lock: bool = False, archived: bool | None = False
    ) -> Report:
        """`archived`: só os em uso (False), só os arquivados (True) ou qualquer um (None)."""
        query = select(Report).where(
            Report.id == report_id, Report.organization_id == self.organization_id
        )
        if archived is not None:
            query = query.where(
                Report.archived_at.is_not(None) if archived else Report.archived_at.is_(None)
            )
        if lock:
            query = query.with_for_update()  # salvamentos do mesmo relatório, um de cada vez
        report = await self.session.scalar(query)
        if report is None:
            raise NotFoundError("Relatório não encontrado.")
        return report

    async def _version(self, report: Report, number: int) -> ReportVersion:
        version = await self.session.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report.id, ReportVersion.number == number
            )
        )
        if version is None:
            raise NotFoundError(f"O relatório não tem a versão {number}.")
        return version

    async def _ensure_base(self, report: Report, base_version: int) -> None:
        if base_version == report.current_version:
            return
        current = await self._version(report, report.current_version)
        who = await self._users({current.created_by})
        name = who[current.created_by].name if current.created_by in who else "Outra pessoa"
        when = current.created_at.astimezone(TIMEZONE).strftime("%d/%m às %H:%M")
        raise VersionConflictError(
            f"{name} salvou a versão {current.number} em {when}, depois da versão "
            f"{base_version} que você abriu. Abra a versão atual ou salve como cópia.",
            details={
                "current_version": current.number,
                "saved_by": name,
                "saved_at": current.created_at.isoformat(),
            },
        )

    async def _ensure_free_name(self, name: str) -> None:
        taken = await self.session.scalar(
            select(Report.id).where(
                Report.organization_id == self.organization_id,
                Report.name_key == label_key(name),
                Report.archived_at.is_(None),
            )
        )
        if taken is not None:
            raise DuplicateReportNameError(f"Já existe um relatório chamado “{name}”.")

    async def _ensure_free_code(
        self, code: int, category_id: uuid.UUID | None, exclude: uuid.UUID | None = None
    ) -> None:
        query = select(Report).where(
            Report.organization_id == self.organization_id,
            in_folder(category_id),
            Report.code == code,
        )
        if exclude is not None:
            query = query.where(Report.id != exclude)
        taken = await self.session.scalar(query)
        if taken is not None:
            where = " (arquivado)" if taken.archived_at else ""
            raise DuplicateReportCodeError(
                f"O código {code:03d} já é do relatório “{taken.name}”{where} nesta pasta."
            )

    async def _flush_name(self, name: str) -> None:
        # Dois pedidos ao mesmo tempo com o mesmo nome (ou código): os índices únicos decidem.
        try:
            await self.session.flush()
        except IntegrityError as exc:
            if "uq_reports_active_name" in str(exc.orig):
                raise DuplicateReportNameError(f"Já existe um relatório chamado “{name}”.") from exc
            if "uq_reports_organization_id_category_id_code" in str(exc.orig):
                message = "Este código acabou de ser usado. Escolha outro."
                raise DuplicateReportCodeError(message) from exc
            raise

    def _new_version(
        self,
        report: Report,
        number: int,
        definition: dict[str, Any],
        errors: list[Issue],
        *,
        source: VersionSource,
        note: str | None,
        restored_from: int | None = None,
    ) -> ReportVersion:
        version = ReportVersion(
            organization_id=self.organization_id,
            report_id=report.id,
            number=number,
            definition=definition,
            schema_version=int(definition.get("schema_version", 1)),
            source=source.value,
            restored_from=restored_from,
            note=note,
            problem_count=len(errors),
            data_source_ids=sorted(
                {str(d.get("source_id")) for d in definition["data"]["datasets"]}
            ),
            created_by=self.user.id,
        )
        self.session.add(version)
        return version

    async def _append(
        self,
        report: Report,
        definition: dict[str, Any],
        errors: list[Issue],
        source: VersionSource,
        note: str | None,
        *,
        restored_from: int | None = None,
    ) -> ReportVersion:
        number = report.current_version + 1
        version = self._new_version(
            report,
            number,
            definition,
            errors,
            source=source,
            note=note,
            restored_from=restored_from,
        )
        report.current_version = number
        report.updated_by = self.user.id
        try:
            await self.session.flush()
        except IntegrityError as exc:  # outro salvamento levou este número (defesa extra)
            raise VersionConflictError(
                "Outra pessoa acabou de salvar este relatório. Abra a versão atual ou salve como "
                "cópia."
            ) from exc
        return version

    async def _users(self, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, UserRef]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return {}
        rows = await self.session.scalars(select(User).where(User.id.in_(wanted)))
        return {user.id: UserRef(id=user.id, name=user.full_name) for user in rows}

    async def _sources(self, ids: set[str]) -> dict[str, SourceRef]:
        valid = set()
        for value in ids:
            try:
                valid.add(uuid.UUID(value))
            except ValueError:
                continue
        if not valid:
            return {}
        rows = await self.session.scalars(
            select(DataSource).where(
                DataSource.id.in_(valid), DataSource.organization_id == self.organization_id
            )
        )
        return {str(s.id): SourceRef(id=s.id, name=s.name) for s in rows}

    @staticmethod
    def _version_out(version: ReportVersion, users: dict[uuid.UUID, UserRef]) -> VersionOut:
        return VersionOut(
            number=version.number,
            source=version.source,
            restored_from=version.restored_from,
            note=version.note,
            problem_count=version.problem_count,
            created_at=version.created_at,
            created_by=users.get(version.created_by) if version.created_by else None,
        )

    @staticmethod
    def _summary(
        report: Report,
        version: ReportVersion,
        users: dict[uuid.UUID, UserRef],
        sources: dict[str, SourceRef],
        categories: dict[uuid.UUID, CategoryRef],
    ) -> ReportSummaryOut:
        return ReportSummaryOut(
            id=report.id,
            code=report.code,
            name=report.name,
            description=report.description,
            category=categories.get(report.category_id) if report.category_id else None,
            current_version=report.current_version,
            created_at=report.created_at,
            updated_at=report.updated_at,
            updated_by=users.get(report.updated_by) if report.updated_by else None,
            needs_attention=version.problem_count > 0,
            data_sources=[sources[s] for s in version.data_source_ids if s in sources],
            archived_at=report.archived_at,
        )

    async def _detail(
        self,
        report: Report,
        version: ReportVersion,
        errors: list[Issue],
        warnings: list[Issue],
    ) -> ReportDetailOut:
        await self.session.refresh(report)
        users = await self._users({report.updated_by, version.created_by})
        sources = await self._sources(set(version.data_source_ids))
        summary = self._summary(report, version, users, sources, await self._categories())
        return ReportDetailOut(
            **summary.model_dump(),
            version=self._version_out(version, users),
            definition=version.definition,
            errors=issues_out(errors),
            warnings=issues_out(warnings),
        )

    async def _categories(self) -> dict[uuid.UUID, CategoryRef]:
        rows = (
            await self.session.execute(
                select(ReportCategory.id, ReportCategory.name, ReportCategory.parent_id).where(
                    ReportCategory.organization_id == self.organization_id
                )
            )
        ).all()
        names = {id_: name for id_, name, _ in rows}
        return {
            id_: CategoryRef(
                id=id_,
                name=name,
                parent=ParentRef(id=parent, name=names[parent]) if parent in names else None,
            )
            for id_, name, parent in rows
        }

    async def _ensure_category(self, category_id: uuid.UUID) -> ReportCategory:
        category = await self.session.scalar(
            select(ReportCategory).where(
                ReportCategory.id == category_id,
                ReportCategory.organization_id == self.organization_id,
            )
        )
        if category is None:
            raise NotFoundError("Esta categoria não existe.")
        return category

    async def _ensure_folder(self, category_id: uuid.UUID) -> None:
        """Relatório novo (ou movido) fica numa subcategoria ou numa categoria sem subcategorias."""
        category = await self._ensure_category(category_id)
        has_children = await self.session.scalar(
            select(ReportCategory.id).where(ReportCategory.parent_id == category.id).limit(1)
        )
        if has_children is not None:
            raise InvalidFolderError(
                f"“{category.name}” tem subcategorias: escolha uma delas para o relatório."
            )

    async def _move(self, report: Report, category_id: uuid.UUID | None, code: int) -> None:
        """Muda a pasta (e o código, se o dele já existe lá): não cria versão; fica na auditoria."""
        names = await self._categories()
        before = names.get(report.category_id) if report.category_id else None
        after = names.get(category_id) if category_id else None
        details: dict[str, Any] = {"before": _path(before), "after": _path(after)}
        if code != report.code:
            details["code"] = {"before": report.code, "after": code}
        report.category_id, report.code = category_id, code
        report.updated_by = self.user.id
        await self._flush_name(report.name)
        await self._audit("report.moved", report, details)
        await self.session.commit()

    async def _audit(
        self,
        action: str,
        report: Report,
        details: dict[str, Any],
        *,
        actor_type: ActorType = ActorType.USER,
    ) -> None:
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            actor_type=actor_type,
            resource_type="report",
            resource_id=str(report.id),
            client=self.client,
            details={"name": report.name, **details},
        )
