"""Agendamentos de relatórios (tela “Agendamentos”, para quem monta relatórios)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import Client, DbSession, Limiter, Principal, SettingsDep, require_permission
from app.core.rate_limit import SCHEDULE_RUN_PER_USER
from app.permissions.catalog import Permission
from app.schedules.message import VARIABLES
from app.schedules.schemas import (
    LastRun,
    PersonRef,
    PreviewOut,
    ReportRef,
    Run,
    ScheduleIn,
    ScheduleOut,
    When,
)
from app.schedules.service import ScheduleService, ScheduleView
from app.schedules.timing import describe, upcoming

router = APIRouter(prefix="/schedules", tags=["schedules"])

Scheduler = Annotated[
    Principal,
    Depends(
        require_permission(
            Permission.REPORT_CREATE, Permission.REPORT_RUN, Permission.REPORT_EXPORT
        )
    ),
]


def _service(
    principal: Scheduler, session: DbSession, settings: SettingsDep, client: Client
) -> ScheduleService:
    return ScheduleService(session, settings, principal.user, principal.permissions, client)


Service = Annotated[ScheduleService, Depends(_service)]


def _out(view: ScheduleView) -> ScheduleOut:
    s, run = view.schedule, view.last_run
    return ScheduleOut(
        id=s.id,
        report=ReportRef(
            id=view.report.id, code=view.report.code, name=view.report.name, folder=view.folder
        ),
        frequency=s.frequency,
        weekdays=s.weekdays,
        month_day=s.month_day,
        time_of_day=s.time_of_day,
        description=view.description,
        formats=s.formats,
        answers=s.answers,
        recipients=s.recipients,
        subject=s.subject,
        body=s.body,
        empty_behavior=s.empty_behavior,
        active=s.active,
        paused_reason=s.paused_reason,
        next_run_at=s.next_run_at,
        last_run=LastRun(status=run.status, at=run.at, error=run.detail) if run else None,
        created_by=(
            PersonRef(id=view.creator.id, full_name=view.creator.full_name)
            if view.creator
            else None
        ),
        can_edit=view.can_edit,
    )


@router.get("", response_model=list[ScheduleOut])
async def list_schedules(_: Scheduler, service: Service) -> list[ScheduleOut]:
    return [_out(view) for view in await service.all()]


@router.get("/fields", response_model=dict[str, str])
async def email_fields(_: Scheduler) -> dict[str, str]:
    """Os campos automáticos do assunto e do texto do e-mail, com o que cada um vira."""
    return VARIABLES


@router.post("/preview", response_model=PreviewOut)
async def preview(body: When, _: Scheduler) -> PreviewOut:
    """A frase e os próximos três horários (para a tela mostrar antes de salvar)."""
    return PreviewOut(
        description=describe(body.frequency, body.weekdays, body.month_day, body.time_of_day),
        next_runs=upcoming(
            body.frequency, body.weekdays, body.month_day, body.time_of_day, datetime.now(UTC)
        ),
    )


@router.post("", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
async def create_schedule(body: ScheduleIn, _: Scheduler, service: Service) -> ScheduleOut:
    schedule = await service.create(body)
    return _out(await service.get(schedule.id))


@router.get("/{schedule_id}", response_model=ScheduleOut)
async def get_schedule(schedule_id: uuid.UUID, _: Scheduler, service: Service) -> ScheduleOut:
    return _out(await service.get(schedule_id))


@router.put("/{schedule_id}", response_model=ScheduleOut)
async def update_schedule(
    schedule_id: uuid.UUID, body: ScheduleIn, _: Scheduler, service: Service
) -> ScheduleOut:
    await service.update(schedule_id, body)
    return _out(await service.get(schedule_id))


@router.post("/{schedule_id}/pause", response_model=ScheduleOut)
async def pause_schedule(schedule_id: uuid.UUID, _: Scheduler, service: Service) -> ScheduleOut:
    await service.set_active(schedule_id, False)
    return _out(await service.get(schedule_id))


@router.post("/{schedule_id}/resume", response_model=ScheduleOut)
async def resume_schedule(schedule_id: uuid.UUID, _: Scheduler, service: Service) -> ScheduleOut:
    await service.set_active(schedule_id, True)
    return _out(await service.get(schedule_id))


@router.post("/{schedule_id}/run", response_model=ScheduleOut)
async def run_schedule(
    schedule_id: uuid.UUID, principal: Scheduler, service: Service, limiter: Limiter
) -> ScheduleOut:
    """“Enviar agora”: roda e envia já, sem mudar os próximos horários."""
    await limiter.hit(SCHEDULE_RUN_PER_USER, str(principal.user.id))
    await service.run_now(schedule_id)
    return _out(await service.get(schedule_id))


@router.get("/{schedule_id}/runs", response_model=list[Run])
async def schedule_runs(schedule_id: uuid.UUID, _: Scheduler, service: Service) -> list[Run]:
    """As últimas 20 execuções: quando, como foi e para quantas pessoas."""
    return [
        Run(
            id=r.id,
            at=r.at,
            manual=r.manual,
            status=r.status,
            detail=r.detail,
            recipients=r.recipients,
        )
        for r in await service.runs(schedule_id)
    ]


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(schedule_id: uuid.UUID, _: Scheduler, service: Service) -> None:
    await service.delete(schedule_id)
