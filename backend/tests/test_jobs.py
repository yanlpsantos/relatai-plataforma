"""Fila de trabalhos em segundo plano e o robô que os roda."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.models import AuditLog
from app.core.config import Settings
from app.jobs import handlers, queue
from app.jobs.handlers import JobError
from app.jobs.models import Job, JobStatus, WorkerHeartbeat
from app.jobs.worker import Worker
from app.organizations.models import Organization
from app.users.models import User
from tests.conftest import UserFactory, auth_header, login
from tests.test_report_definition import admin_token, example, source_id  # noqa: F401
from tests.test_saved_reports import create


@pytest.fixture
def worker(settings: Settings, session_factory: async_sessionmaker[AsyncSession]) -> Worker:
    return Worker(settings, session_factory, worker_id="robo-teste")


async def _job(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id, populate_existing=True)
    assert job is not None
    return job


async def _enqueue(
    session: AsyncSession, user: User, kind: str, payload: dict[str, Any], **extra: Any
) -> Job:
    job = await queue.enqueue(
        session,
        organization_id=user.organization_id,
        kind=kind,
        payload=payload,
        created_by=user.id,
        **extra,
    )
    await session.commit()
    return job


async def test_robo_exporta_um_relatorio_em_nome_de_quem_pediu(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    worker: Worker,
    source_id: str,  # noqa: F811
) -> None:
    admin = await make_user(full_name="Ana Admin")
    token = await login(client, admin.email)
    report = (await create(client, token, example(source_id))).json()
    job = await _enqueue(
        session, admin, "report.export", {"report_id": report["id"], "kind": "pdf", "values": {}}
    )

    assert await worker.run_once() == 1
    done = await _job(session, job.id)
    assert done.status == JobStatus.SUCCEEDED.value
    assert (done.attempts, done.worker_id, done.error) == (1, "robo-teste", None)
    assert done.result is not None and done.result["filename"].endswith(".pdf")
    assert done.result["bytes"] > 1000
    assert done.started_at is not None and done.finished_at is not None
    # Na auditoria, como a própria pessoa, marcado como feito pelo robô.
    audit = await session.scalar(
        select(AuditLog).where(AuditLog.action == "report.exported").order_by(AuditLog.id.desc())
    )
    assert audit is not None and audit.actor_user_id == admin.id
    assert audit.user_agent == "RelatAI (robô)"
    assert await worker.run_once() == 0  # a fila ficou vazia


async def test_falhas_explicadas_e_sem_nova_tentativa(
    session: AsyncSession, make_user: UserFactory, worker: Worker
) -> None:
    admin = await make_user()
    missing = await _enqueue(
        session, admin, "report.export", {"report_id": str(uuid.uuid4()), "kind": "pdf"}
    )
    unknown = await _enqueue(session, admin, "nao.existe", {})
    nobody = await make_user(role=None)
    no_permission = await _enqueue(session, nobody, "report.export", {"report_id": "x"})
    malformed = await _enqueue(session, admin, "report.export", {"report_id": "x", "kind": "pdf"})
    await worker.run_once()

    expected = {
        missing.id: "Relatório não encontrado.",
        unknown.id: "Tipo de trabalho desconhecido: nao.existe.",
        no_permission.id: "Quem criou este trabalho não tem mais permissão para isso.",
        malformed.id: "O trabalho veio com dados inválidos.",
    }
    for job_id, message in expected.items():
        job = await _job(session, job_id)
        assert (job.status, job.error, job.attempts) == (JobStatus.FAILED.value, message, 1)


async def test_pessoa_desativada(
    session: AsyncSession, make_user: UserFactory, worker: Worker
) -> None:
    admin = await make_user()
    job = await _enqueue(session, admin, "report.export", {"report_id": str(uuid.uuid4())})
    await session.execute(update(User).where(User.id == admin.id).values(is_active=False))
    await session.commit()
    await worker.run_once()
    assert (await _job(session, job.id)).error == (
        "Quem criou este trabalho não está mais ativo no RelatAI."
    )


async def test_falha_passageira_tenta_de_novo_mais_tarde(
    session: AsyncSession,
    make_user: UserFactory,
    worker: Worker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[uuid.UUID] = []

    async def flaky(_session: AsyncSession, _settings: Settings, job: Job) -> dict[str, Any]:
        calls.append(job.id)
        raise JobError("O banco de dados não respondeu.", retry=True)

    monkeypatch.setitem(handlers.HANDLERS, "teste.instavel", flaky)
    monkeypatch.setattr("app.jobs.worker.HANDLERS", handlers.HANDLERS)
    admin = await make_user()
    job = await _enqueue(session, admin, "teste.instavel", {}, max_attempts=2)

    await worker.run_once()
    first = await _job(session, job.id)
    assert (first.status, first.attempts, first.worker_id) == (JobStatus.QUEUED.value, 1, None)
    assert first.run_after > datetime.now(UTC) + timedelta(seconds=50)  # daqui a 1 min
    assert await worker.run_once() == 0  # ainda não é hora

    await session.execute(update(Job).where(Job.id == job.id).values(run_after=func.now()))
    await session.commit()
    await worker.run_once()
    last = await _job(session, job.id)
    assert (last.status, last.attempts, last.error) == (
        JobStatus.FAILED.value,
        2,
        "O banco de dados não respondeu.",
    )
    assert len(calls) == 2


async def test_cada_trabalho_so_ve_a_propria_organizacao(
    session: AsyncSession,
    make_user: UserFactory,
    worker: Worker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = Organization(name="Outra", slug=f"outra-{uuid.uuid4().hex[:8]}")
    session.add(other)
    await session.flush()
    await make_user(org=other)

    async def count(session: AsyncSession, _settings: Settings, _job: Job) -> dict[str, Any]:
        return {
            "organizations": await session.scalar(select(func.count()).select_from(Organization)),
            "users": await session.scalar(select(func.count()).select_from(User)),
        }

    monkeypatch.setitem(handlers.HANDLERS, "teste.contar", count)
    admin = await make_user()
    job = await _enqueue(session, admin, "teste.contar", {})
    await worker.run_once()
    assert (await _job(session, job.id)).result == {"organizations": 1, "users": 1}


async def test_trabalho_de_robo_que_caiu_volta_para_a_fila(
    session: AsyncSession, make_user: UserFactory
) -> None:
    admin = await make_user()
    old = datetime.now(UTC) - timedelta(minutes=5)
    stuck = await _enqueue(session, admin, "report.export", {})
    gone = await _enqueue(session, admin, "report.export", {}, max_attempts=1)
    for job in (stuck, gone):
        await session.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(status="running", attempts=1, worker_id="caiu", heartbeat_at=old)
        )
    await session.commit()
    assert await queue.recover_stale(session) == 2
    assert (await _job(session, stuck.id)).status == JobStatus.QUEUED.value
    failed = await _job(session, gone.id)
    assert (failed.status, failed.error) == ("failed", "O robô parou no meio deste trabalho.")


async def test_estado_do_robo_na_tela(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    analyst = await make_user(role="analyst")
    token = await login(client, analyst.email)
    off = (await client.get("/api/v1/jobs/status", headers=auth_header(token))).json()
    assert off == {"online": False, "last_seen_at": None, "queued": 0, "running": 0}

    started = datetime.now(UTC)
    await queue.beat(session, "robo-1", started)
    await _enqueue(session, analyst, "report.export", {})
    on = (await client.get("/api/v1/jobs/status", headers=auth_header(token))).json()
    assert (on["online"], on["queued"], on["running"]) == (True, 1, 0)

    # Robô que parou de dar sinal conta como desligado; o que saiu do ar some da lista.
    await session.execute(update(WorkerHeartbeat).values(seen_at=started - timedelta(minutes=10)))
    await session.commit()
    stale = (await client.get("/api/v1/jobs/status", headers=auth_header(token))).json()
    assert stale["online"] is False and stale["last_seen_at"] is not None
    await queue.stop(session, "robo-1")
    assert await session.get(WorkerHeartbeat, "robo-1") is None

    viewer = await login(client, (await make_user(role="viewer")).email)
    denied = await client.get("/api/v1/jobs/status", headers=auth_header(viewer))
    assert denied.status_code == 403
