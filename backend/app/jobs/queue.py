"""Pôr trabalhos na fila e o que o robô faz com eles (pegar, concluir, falhar, recuperar).

Quem cria um trabalho controla o commit (o trabalho entra junto com o resto da ação). O robô usa
o escopo de sistema para olhar a fila de todas as organizações e o de cada organização para
fazer o trabalho (ver `worker.py`).
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.models import ERROR_MAX, Job, JobStatus, WorkerHeartbeat

# Esperas entre tentativas (falhas passageiras: banco do cliente fora do ar, por exemplo).
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
# Robô sem dar sinal há mais que isto: considerado desligado; trabalho dele volta para a fila.
STALE_AFTER = timedelta(seconds=90)


async def enqueue(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    kind: str,
    payload: dict[str, Any],
    created_by: uuid.UUID | None,
    run_after: datetime | None = None,
    max_attempts: int = 3,
) -> Job:
    job = Job(
        organization_id=organization_id,
        kind=kind,
        payload=payload,
        created_by=created_by,
        status=JobStatus.QUEUED.value,
        attempts=0,
        max_attempts=max_attempts,
    )
    if run_after is not None:
        job.run_after = run_after
    session.add(job)
    await session.flush()
    return job


async def claim(session: AsyncSession, worker_id: str) -> Job | None:
    """Pega o próximo trabalho da fila (ninguém mais pega o mesmo) e o marca como rodando."""
    now = datetime.now(UTC)
    job = await session.scalar(
        select(Job)
        .where(Job.status == JobStatus.QUEUED.value, Job.run_after <= now)
        .order_by(Job.run_after, Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        await session.rollback()
        return None
    job.status = JobStatus.RUNNING.value
    job.worker_id = worker_id
    job.attempts += 1
    job.started_at = job.heartbeat_at = now
    job.error = None
    await session.commit()
    return job


async def succeed(session: AsyncSession, job_id: uuid.UUID, result: dict[str, Any]) -> None:
    await session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(status=JobStatus.SUCCEEDED.value, finished_at=func.now(), result=result)
    )
    await session.commit()


async def fail(session: AsyncSession, job: Job, message: str, *, retry: bool) -> bool:
    """Registra a falha. Com nova tentativa possível, o trabalho volta à fila mais tarde (e a
    função devolve True); senão, fica como falhou."""
    again = retry and job.attempts < job.max_attempts
    values: dict[str, Any] = {"error": message[:ERROR_MAX]}
    if again:
        delay = RETRY_DELAYS[min(job.attempts, len(RETRY_DELAYS)) - 1]
        values |= {
            "status": JobStatus.QUEUED.value,
            "run_after": datetime.now(UTC) + delay,
            "worker_id": None,
        }
    else:
        values |= {"status": JobStatus.FAILED.value, "finished_at": func.now()}
    await session.execute(update(Job).where(Job.id == job.id).values(**values))
    await session.commit()
    return again


async def beat(session: AsyncSession, worker_id: str, started_at: datetime) -> None:
    """Sinal de vida do robô e dos trabalhos que ele está rodando."""
    now = datetime.now(UTC)
    row = await session.get(WorkerHeartbeat, worker_id)
    if row is None:
        session.add(WorkerHeartbeat(worker_id=worker_id, started_at=started_at, seen_at=now))
    else:
        row.seen_at = now
    await session.execute(
        update(Job)
        .where(Job.worker_id == worker_id, Job.status == JobStatus.RUNNING.value)
        .values(heartbeat_at=now)
    )
    await session.commit()


async def recover_stale(session: AsyncSession) -> int:
    """Trabalhos de um robô que caiu no meio: voltam à fila (contam como uma tentativa)."""
    limit = datetime.now(UTC) - STALE_AFTER
    stale = list(
        await session.scalars(
            select(Job)
            .where(Job.status == JobStatus.RUNNING.value, Job.heartbeat_at < limit)
            .with_for_update(skip_locked=True)
        )
    )
    for job in stale:
        if job.attempts < job.max_attempts:
            job.status = JobStatus.QUEUED.value
            job.worker_id = None
        else:
            job.status = JobStatus.FAILED.value
            job.finished_at = datetime.now(UTC)
        job.error = "O robô parou no meio deste trabalho."
    await session.commit()
    return len(stale)


async def stop(session: AsyncSession, worker_id: str) -> None:
    """O robô saiu do ar de propósito: some da lista de robôs ligados."""
    row = await session.get(WorkerHeartbeat, worker_id)
    if row is not None:
        await session.delete(row)
        await session.commit()


async def workers_online(session: AsyncSession) -> tuple[int, datetime | None]:
    """Quantos robôs deram sinal há pouco e quando foi o último sinal."""
    limit = datetime.now(UTC) - STALE_AFTER
    count, last = (
        await session.execute(
            select(
                func.count().filter(WorkerHeartbeat.seen_at >= limit),
                func.max(WorkerHeartbeat.seen_at),
            )
        )
    ).one()
    return int(count), last
