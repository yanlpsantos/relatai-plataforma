"""O robô de trabalhos em segundo plano, visto pela tela “Agendamentos”."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.deps import DbSession, Principal, require_permission
from app.jobs.models import Job, JobStatus
from app.jobs.queue import workers_online
from app.permissions.catalog import Permission

router = APIRouter(prefix="/jobs", tags=["jobs"])

Creator = Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))]


class WorkerStatus(BaseModel):
    # Algum robô deu sinal de vida há pouco (senão, nada agendado roda).
    online: bool
    last_seen_at: datetime | None
    # Trabalhos desta organização esperando e rodando agora.
    queued: int
    running: int


@router.get("/status", response_model=WorkerStatus)
async def worker_status(principal: Creator, session: DbSession) -> WorkerStatus:
    online, last_seen = await workers_online(session)
    counts = dict(
        (
            await session.execute(
                select(Job.status, func.count())
                .where(
                    Job.organization_id == principal.organization_id,
                    Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
                )
                .group_by(Job.status)
            )
        ).all()
    )
    return WorkerStatus(
        online=online > 0,
        last_seen_at=last_seen,
        queued=counts.get(JobStatus.QUEUED.value, 0),
        running=counts.get(JobStatus.RUNNING.value, 0),
    )
