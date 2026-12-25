"""O que o robô sabe fazer: um tipo de trabalho (`Job.kind`) → uma função.

Cada função recebe uma sessão que só vê a organização do trabalho e roda **em nome de quem
criou o trabalho**, com as permissões que a pessoa tem agora (desativada ou sem permissão, o
trabalho falha). Devolve um resumo do resultado (vai para `Job.result`).
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import study
from app.core.config import Settings

# Reexportados: quem já importava daqui continua funcionando.
from app.jobs.acting import ROBOT as ROBOT
from app.jobs.acting import Handler as Handler
from app.jobs.acting import JobError as JobError
from app.jobs.acting import acting_user as acting_user
from app.jobs.models import Job
from app.mail.service import Attachment, enqueue_email
from app.organizations.models import Organization
from app.permissions.catalog import Permission
from app.reports.models import Report
from app.reports.parameters import local_today
from app.reports.service import ReportService
from app.schedules.answers import schedule_values
from app.schedules.message import EMPTY_NOTE, fill, outside_domains, paragraphs
from app.schedules.message import context as message_context
from app.schedules.models import ReportSchedule
from app.schedules.timing import describe
from app.users.models import User
from app.users.service import first_name


async def report_export(session: AsyncSession, settings: Settings, job: Job) -> dict[str, Any]:
    """Roda um relatório salvo e gera o arquivo (PDF ou Excel), como o “Exportar” da tela."""
    user, permissions = await acting_user(
        session, job, Permission.REPORT_RUN, Permission.REPORT_EXPORT
    )
    payload = job.payload
    try:
        report_id = uuid.UUID(str(payload["report_id"]))
        kind = payload["kind"]
        if kind not in ("pdf", "excel"):
            raise ValueError(kind)
    except (KeyError, ValueError):
        raise JobError("O trabalho veio com dados inválidos.") from None
    service = ReportService(session, settings, user, ROBOT)
    exported = await service.export(
        report_id,
        payload.get("values") or {},
        kind,
        version=payload.get("version"),
        can_edit=Permission.REPORT_EDIT.value in permissions,
    )
    return {
        "filename": exported.filename,
        "bytes": len(exported.content),
        "cut": list(exported.cut) if exported.cut else None,
    }


MEDIA = {
    "pdf": "application/pdf",
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


async def schedule_run(session: AsyncSession, settings: Settings, job: Job) -> dict[str, Any]:
    """Um agendamento venceu (ou alguém pediu “Enviar agora”): roda o relatório com as respostas
    do dia, gera os arquivos e põe o e-mail na caixa de saída (o envio é do despachante)."""
    try:
        schedule_id = uuid.UUID(str(job.payload["schedule_id"]))
    except (KeyError, ValueError):
        raise JobError("O trabalho veio com dados inválidos.") from None
    schedule = await session.get(ReportSchedule, schedule_id)
    if schedule is None:
        raise JobError("O agendamento foi excluído.")
    user, permissions = await acting_user(
        session, job, Permission.REPORT_RUN, Permission.REPORT_EXPORT
    )
    organization = await session.get(Organization, job.organization_id)
    recipients = list(schedule.recipients)
    if not recipients:
        raise JobError("O agendamento não tem destinatários.")
    domains = organization.email_domains if organization else []
    if outside := outside_domains(recipients, domains):
        raise JobError(
            f"A empresa só permite enviar para {', '.join(domains)}: {', '.join(outside)}."
        )

    service = ReportService(session, settings, user, ROBOT)
    definition, _ = await service.questions(schedule.report_id)
    values = schedule_values(definition, schedule.answers, local_today())
    files: list[Attachment] = []
    summary: list[dict[str, Any]] = []
    rows = 0
    for kind in schedule.formats:
        exported = await service.export(
            schedule.report_id,
            values,
            kind,  # type: ignore[arg-type]
            can_edit=Permission.REPORT_EDIT.value in permissions,
        )
        rows = max(rows, exported.rows)
        files.append(Attachment(exported.filename, MEDIA[kind], exported.content))
        summary.append(
            {
                "filename": exported.filename,
                "bytes": len(exported.content),
                "cut": list(exported.cut) if exported.cut else None,
                "rows": exported.rows,
            }
        )
    if rows == 0 and schedule.empty_behavior == "skip":
        return {"files": summary, "skipped": "empty"}
    limit = settings.email_max_attachment_mb * 1024 * 1024
    if sum(len(f.content) for f in files) > limit:
        raise JobError(
            f"Os arquivos passaram de {settings.email_max_attachment_mb} MB, o limite do e-mail. "
            "Escolha um formato só ou filtre mais o relatório."
        )

    report = await session.get(Report, schedule.report_id)
    creator = user.full_name
    values_ = message_context(
        report_name=report.name if report else "",
        report_code=report.code if report else 0,
        creator=creator,
        now=datetime.now(UTC),
    )
    body = fill(schedule.body, values_)
    email = await enqueue_email(
        session,
        to=recipients[0],
        recipients=recipients,
        template="scheduled_report",
        subject=fill(schedule.subject, values_)[:255],
        context={
            "body": body,
            "paragraphs": paragraphs(body),
            "empty_note": EMPTY_NOTE if rows == 0 else None,
            "files": [f.filename for f in files],
            "creator": creator,
            "organization": organization.name if organization else "",
        },
        organization_id=job.organization_id,
        attachments=files,
    )
    await session.commit()
    return {
        "files": summary,
        "email": {"outbox_id": str(email.id), "recipients": len(recipients)},
    }


async def notify_schedule_failure(
    session: AsyncSession, settings: Settings, job: Job, reason: str
) -> None:
    """A última tentativa de um envio agendado falhou: avisa quem criou o agendamento."""
    schedule_id = job.payload.get("schedule_id")
    schedule = (
        await session.get(ReportSchedule, uuid.UUID(str(schedule_id))) if schedule_id else None
    )
    creator = await session.get(User, job.created_by) if job.created_by else None
    if schedule is None or creator is None or not creator.is_active:
        return
    report = await session.get(Report, schedule.report_id)
    await enqueue_email(
        session,
        to=creator.email,
        template="schedule_failed",
        context={
            "name": first_name(creator.full_name),
            "report": report.name if report else "",
            "when": describe(
                schedule.frequency,  # type: ignore[arg-type]
                schedule.weekdays,
                schedule.month_day,
                schedule.time_of_day,
            ).lower(),
            "reason": reason,
            "link": settings.app_url(f"/agendamentos/{schedule.id}"),
        },
        organization_id=job.organization_id,
    )
    await session.commit()


FailureHook = Callable[[AsyncSession, Settings, Job, str], Awaitable[None]]
# Depois da última tentativa que falhou (com a sessão da organização do trabalho).
ON_FAILURE: dict[str, FailureHook] = {
    "schedule.run": notify_schedule_failure,
    study.KIND: study.study_failed,
}


HANDLERS: dict[str, Handler] = {
    "report.export": report_export,
    "schedule.run": schedule_run,
    study.KIND: study.run_study,
}
