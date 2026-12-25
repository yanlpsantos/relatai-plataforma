"""Criar, mudar, pausar e excluir agendamentos — e o robô pondo os vencidos na fila.

- Quem monta relatórios agenda; o agendamento roda **em nome de quem o criou**. Mudar ou excluir:
  quem criou ou um administrador (`user:manage`). Todos que montam relatórios veem a lista.
- As respostas às perguntas são conferidas ao salvar (como se o relatório rodasse hoje).
- Pausado não tem próximo horário; retomar calcula a partir de agora (o que passou não roda).
- Quem criou foi desativado: o agendamento pausa sozinho na próxima vez em que venceria.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, PermissionDeniedError
from app.jobs.models import Job
from app.jobs.queue import enqueue
from app.mail.models import EmailOutbox, OutboxStatus
from app.organizations.models import Organization
from app.permissions.catalog import Permission
from app.reports.models import Report, ReportCategory
from app.reports.parameters import local_today, resolve_parameters
from app.reports.service import ReportService
from app.schedules.answers import schedule_values
from app.schedules.message import (
    MAX_RECIPIENTS,
    normalize_recipients,
    outside_domains,
    unknown_fields,
)
from app.schedules.models import ReportSchedule
from app.schedules.schemas import ScheduleIn
from app.schedules.timing import describe, next_run
from app.users.models import User

CREATOR_GONE = "Quem criou o agendamento foi desativado. Peça a outra pessoa para recriá-lo."


class InvalidEmailSetupError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_email_setup"
    message = "Confira o e-mail do agendamento."


class InvalidAnswersError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_answers"
    message = "Algumas respostas às perguntas do relatório têm problemas."


@dataclass
class RunView:
    id: uuid.UUID
    at: datetime
    manual: bool
    status: str
    detail: str | None
    recipients: int


def run_view(job: Job, emails: dict[uuid.UUID, EmailOutbox]) -> RunView:
    """O que a pessoa vê de uma execução: o trabalho do robô e, depois, o e-mail."""
    manual = bool(job.payload.get("manual"))
    result = job.result or {}
    email = result.get("email") or {}
    count = int(email.get("recipients") or 0)
    status_, detail = job.status, job.error
    if job.status == "succeeded":
        if result.get("skipped") == "empty":
            status_, detail = "skipped", "O relatório não trouxe registros; nada foi enviado."
        else:
            outbox = emails.get(uuid.UUID(str(email["outbox_id"]))) if email else None
            if outbox is None or outbox.status == OutboxStatus.SENT.value:
                status_, detail = "sent", None
            elif outbox.status == OutboxStatus.FAILED.value:
                status_ = "email_failed"
                detail = "O servidor de e-mail não aceitou a mensagem depois de várias tentativas."
            else:
                status_, detail = "sending", None
    return RunView(job.id, job.created_at, manual, status_, detail, count)


@dataclass
class ScheduleView:
    schedule: ReportSchedule
    report: Report
    folder: str | None
    creator: User | None
    last_run: RunView | None
    can_edit: bool

    @property
    def description(self) -> str:
        s = self.schedule
        return describe(s.frequency, s.weekdays, s.month_day, s.time_of_day)  # type: ignore[arg-type]


def _next(schedule: ReportSchedule, after: datetime) -> datetime:
    return next_run(
        schedule.frequency,  # type: ignore[arg-type]
        schedule.weekdays,
        schedule.month_day,
        schedule.time_of_day,
        after,
    )


class ScheduleService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        user: User,
        permissions: frozenset[str],
        client: ClientInfo,
    ) -> None:
        self.session = session
        self.settings = settings
        self.user = user
        self.permissions = permissions
        self.client = client

    # --- Consultas ----------------------------------------------------------------------------

    def _can_edit(self, schedule: ReportSchedule) -> bool:
        return (
            schedule.created_by == self.user.id or Permission.USER_MANAGE.value in self.permissions
        )

    async def _views(self, schedules: list[ReportSchedule]) -> list[ScheduleView]:
        if not schedules:
            return []
        reports = {
            r.id: r
            for r in await self.session.scalars(
                select(Report).where(Report.id.in_({s.report_id for s in schedules}))
            )
        }
        categories = {
            c.id: c
            for c in await self.session.scalars(
                select(ReportCategory).where(
                    ReportCategory.organization_id == self.user.organization_id
                )
            )
        }
        people_ids = {s.created_by for s in schedules if s.created_by}
        people = (
            {
                u.id: u
                for u in await self.session.scalars(select(User).where(User.id.in_(people_ids)))
            }
            if people_ids
            else {}
        )
        job_ids = {s.last_job_id for s in schedules if s.last_job_id}
        jobs = (
            {j.id: j for j in await self.session.scalars(select(Job).where(Job.id.in_(job_ids)))}
            if job_ids
            else {}
        )

        outbox_ids = [
            uuid.UUID(str(j.result["email"]["outbox_id"]))
            for j in jobs.values()
            if j.result and j.result.get("email")
        ]
        emails = (
            {
                e.id: e
                for e in await self.session.scalars(
                    select(EmailOutbox).where(EmailOutbox.id.in_(outbox_ids))
                )
            }
            if outbox_ids
            else {}
        )

        def folder(report: Report) -> str | None:
            category = categories.get(report.category_id) if report.category_id else None
            if category is None:
                return None
            parent = categories.get(category.parent_id) if category.parent_id else None
            return f"{parent.name} › {category.name}" if parent else category.name

        return [
            ScheduleView(
                schedule=s,
                report=reports[s.report_id],
                folder=folder(reports[s.report_id]),
                creator=people.get(s.created_by) if s.created_by else None,
                last_run=(
                    run_view(jobs[s.last_job_id], emails)
                    if s.last_job_id and s.last_job_id in jobs
                    else None
                ),
                can_edit=self._can_edit(s),
            )
            for s in schedules
            if s.report_id in reports
        ]

    async def all(self) -> list[ScheduleView]:
        schedules = list(
            await self.session.scalars(
                select(ReportSchedule)
                .where(ReportSchedule.organization_id == self.user.organization_id)
                .order_by(ReportSchedule.created_at)
            )
        )
        views = await self._views(schedules)
        # Os ativos primeiro, pelo próximo horário; depois os pausados.
        return sorted(
            views,
            key=lambda v: (
                not v.schedule.active,
                v.schedule.next_run_at or datetime.max.replace(tzinfo=UTC),
            ),
        )

    async def _schedule(self, schedule_id: uuid.UUID, *, edit: bool = False) -> ReportSchedule:
        schedule = await self.session.scalar(
            select(ReportSchedule).where(
                ReportSchedule.id == schedule_id,
                ReportSchedule.organization_id == self.user.organization_id,
            )
        )
        if schedule is None:
            raise NotFoundError("Agendamento não encontrado.")
        if edit and not self._can_edit(schedule):
            raise PermissionDeniedError(
                "Só quem criou o agendamento ou um administrador pode mudá-lo."
            )
        return schedule

    async def get(self, schedule_id: uuid.UUID) -> ScheduleView:
        return (await self._views([await self._schedule(schedule_id)]))[0]

    # --- Escrita ------------------------------------------------------------------------------

    async def _check_email(self, data: ScheduleIn) -> list[str]:
        """Confere destinatários (formato e domínios permitidos), assunto e texto; devolve os
        destinatários prontos para guardar."""
        problems: list[dict[str, str]] = []
        recipients, invalid = normalize_recipients(data.recipients)
        organization = await self.session.get(Organization, self.user.organization_id)
        domains = organization.email_domains if organization else []
        if invalid:
            problems.append(
                {"path": "recipients", "message": f"E-mail inválido: {', '.join(invalid)}."}
            )
        elif not recipients:
            problems.append({"path": "recipients", "message": "Informe pelo menos um e-mail."})
        elif len(recipients) > MAX_RECIPIENTS:
            problems.append(
                {"path": "recipients", "message": f"Até {MAX_RECIPIENTS} destinatários."}
            )
        elif outside := outside_domains(recipients, domains):
            allowed = ", ".join(domains)
            problems.append(
                {
                    "path": "recipients",
                    "message": f"A empresa só permite enviar para {allowed}: {', '.join(outside)}.",
                }
            )
        for field, label in (("subject", "o assunto"), ("body", "o texto")):
            text = getattr(data, field)
            if not text.strip():
                problems.append({"path": field, "message": f"Escreva {label} do e-mail."})
            elif unknown := unknown_fields(text):
                problems.append(
                    {
                        "path": field,
                        "message": f"Campo desconhecido em {label}: {', '.join(unknown)}.",
                    }
                )
        if problems:
            raise InvalidEmailSetupError(problems[0]["message"], details=problems)
        return recipients

    async def _check(self, data: ScheduleIn) -> dict[str, Any]:
        """Confere o relatório e as respostas (como se rodasse hoje); devolve o que guardar."""
        service = ReportService(self.session, self.settings, self.user, self.client)
        definition, _ = await service.questions(data.report_id)  # 404 se não existir
        parameters = {p.key: p for p in definition.data.parameters}
        problems: list[dict[str, str]] = []
        for key, answer in data.answers.items():
            parameter = parameters.get(key)
            if parameter is None:
                problems.append(
                    {"path": key, "message": f"O relatório não tem a pergunta “{key}”."}
                )
            elif answer.relative and parameter.type not in ("date", "datetime"):
                problems.append({"path": key, "message": f"“{parameter.label}” não é uma data."})
        stored = {key: answer.stored() for key, answer in data.answers.items()}
        if not problems:
            values = schedule_values(definition, stored, local_today())
            resolved = resolve_parameters(definition, values)
            problems = [
                {"path": issue.path.removeprefix("values."), "message": issue.message}
                for issue in resolved.errors
            ]
        if problems:
            raise InvalidAnswersError(details=problems)
        return stored

    def _apply(
        self,
        schedule: ReportSchedule,
        data: ScheduleIn,
        answers: dict[str, Any],
        recipients: list[str],
    ) -> None:
        schedule.report_id = data.report_id
        schedule.recipients = recipients
        schedule.subject = data.subject.strip()
        schedule.body = data.body.strip()
        schedule.empty_behavior = data.empty_behavior
        schedule.frequency = data.frequency
        schedule.weekdays = list(data.weekdays)
        schedule.month_day = data.month_day
        schedule.time_of_day = data.time_of_day
        schedule.formats = list(data.formats)
        schedule.answers = answers
        schedule.updated_by = self.user.id
        if schedule.active:
            schedule.next_run_at = _next(schedule, datetime.now(UTC))

    async def create(self, data: ScheduleIn) -> ReportSchedule:
        recipients = await self._check_email(data)
        answers = await self._check(data)
        schedule = ReportSchedule(
            organization_id=self.user.organization_id, created_by=self.user.id, active=True
        )
        self._apply(schedule, data, answers, recipients)
        self.session.add(schedule)
        await self.session.flush()
        await self._audit("schedule.created", schedule)
        await self.session.commit()
        return schedule

    async def update(self, schedule_id: uuid.UUID, data: ScheduleIn) -> ReportSchedule:
        schedule = await self._schedule(schedule_id, edit=True)
        recipients = await self._check_email(data)
        answers = await self._check(data)
        self._apply(schedule, data, answers, recipients)
        await self._audit("schedule.updated", schedule)
        await self.session.commit()
        return schedule

    async def set_active(self, schedule_id: uuid.UUID, active: bool) -> ReportSchedule:
        schedule = await self._schedule(schedule_id, edit=True)
        if active and not schedule.active:
            creator = (
                await self.session.get(User, schedule.created_by) if schedule.created_by else None
            )
            if creator is None or not creator.is_active:
                raise AppError(CREATOR_GONE, code="creator_inactive")
        schedule.active = active
        schedule.paused_reason = None
        schedule.next_run_at = _next(schedule, datetime.now(UTC)) if active else None
        await self._audit("schedule.resumed" if active else "schedule.paused", schedule)
        await self.session.commit()
        return schedule

    async def run_now(self, schedule_id: uuid.UUID) -> Job:
        """“Enviar agora”: roda já (em nome de quem criou), sem mexer nos próximos horários."""
        schedule = await self._schedule(schedule_id, edit=True)
        creator = await self.session.get(User, schedule.created_by) if schedule.created_by else None
        if creator is None or not creator.is_active:
            raise AppError(CREATOR_GONE, code="creator_inactive")
        job = await enqueue(
            self.session,
            organization_id=schedule.organization_id,
            kind="schedule.run",
            payload={
                "schedule_id": str(schedule.id),
                "manual": True,
                "requested_by": str(self.user.id),
            },
            created_by=schedule.created_by,
            max_attempts=1,
        )
        schedule.last_job_id = job.id
        await self._audit("schedule.run_requested", schedule)
        await self.session.commit()
        return job

    async def runs(self, schedule_id: uuid.UUID, limit: int = 20) -> list[RunView]:
        """As últimas execuções, com o que aconteceu com o e-mail de cada uma."""
        await self._schedule(schedule_id)
        jobs = list(
            await self.session.scalars(
                select(Job)
                .where(
                    Job.organization_id == self.user.organization_id,
                    Job.kind == "schedule.run",
                    Job.payload["schedule_id"].astext == str(schedule_id),
                )
                .order_by(Job.created_at.desc())
                .limit(limit)
            )
        )
        outbox_ids = [
            uuid.UUID(str(job.result["email"]["outbox_id"]))
            for job in jobs
            if job.result and job.result.get("email")
        ]
        emails = (
            {
                e.id: e
                for e in await self.session.scalars(
                    select(EmailOutbox).where(EmailOutbox.id.in_(outbox_ids))
                )
            }
            if outbox_ids
            else {}
        )
        return [run_view(job, emails) for job in jobs]

    async def delete(self, schedule_id: uuid.UUID) -> None:
        schedule = await self._schedule(schedule_id, edit=True)
        await self._audit("schedule.deleted", schedule)
        await self.session.delete(schedule)
        await self.session.commit()

    async def _audit(self, action: str, schedule: ReportSchedule) -> None:
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.user.organization_id,
            actor_user_id=self.user.id,
            resource_type="schedule",
            resource_id=str(schedule.id),
            client=self.client,
            details={
                "report_id": str(schedule.report_id),
                "when": describe(
                    schedule.frequency,  # type: ignore[arg-type]
                    schedule.weekdays,
                    schedule.month_day,
                    schedule.time_of_day,
                ),
                "formats": schedule.formats,
            },
        )


# --- O robô -------------------------------------------------------------------------------------


async def enqueue_due(session: AsyncSession, now: datetime | None = None) -> int:
    """Põe na fila os agendamentos vencidos (todas as organizações: escopo de sistema) e calcula
    o próximo horário de cada um. Vários robôs não pegam o mesmo (SKIP LOCKED)."""
    now = now or datetime.now(UTC)
    due = list(
        await session.scalars(
            select(ReportSchedule)
            .where(ReportSchedule.active.is_(True), ReportSchedule.next_run_at <= now)
            .order_by(ReportSchedule.next_run_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        )
    )
    queued = 0
    for schedule in due:
        creator = await session.get(User, schedule.created_by) if schedule.created_by else None
        if creator is None or not creator.is_active:
            schedule.active = False
            schedule.paused_reason = CREATOR_GONE
            schedule.next_run_at = None
            continue
        job = await enqueue(
            session,
            organization_id=schedule.organization_id,
            kind="schedule.run",
            payload={"schedule_id": str(schedule.id)},
            created_by=schedule.created_by,
        )
        schedule.last_run_at = now
        schedule.last_job_id = job.id
        # O que passou enquanto o robô estava desligado roda uma vez só; o próximo é no futuro.
        schedule.next_run_at = _next(schedule, now)
        queued += 1
    await session.commit()
    return queued
