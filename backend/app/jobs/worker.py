"""O robô: roda os trabalhos da fila em segundo plano (`python -m app.jobs.worker`).

- Até `RELATAI_WORKER_CONCURRENCY` trabalhos ao mesmo tempo; procura trabalho novo a cada
  `RELATAI_WORKER_POLL_SECONDS`.
- Dá sinal de vida a cada 15 s (a tela “Agendamentos” mostra se o robô está ligado) e devolve à
  fila o trabalho de um robô que caiu no meio.
- Cada trabalho tem tempo máximo (`RELATAI_JOB_TIMEOUT_SECONDS`). Falha passageira (banco do
  cliente fora do ar, tempo esgotado) tenta de novo mais tarde; o resto falha com o motivo.
- Ao receber SIGTERM/SIGINT, para de pegar trabalho novo e termina os que estão rodando.
"""

import asyncio
import contextlib
import os
import signal
import socket
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.db.all_models  # noqa: F401  (registra os modelos)
from app.catalog.service import SourceUnavailableError
from app.connectors.session import ConnectorError
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.db import tenancy
from app.db.session import create_engine, create_session_factory
from app.jobs import queue
from app.jobs.handlers import HANDLERS, ON_FAILURE, JobError
from app.jobs.models import Job
from app.schedules.service import enqueue_due

log = get_logger("worker")
HEARTBEAT_SECONDS = 15
RECOVER_SECONDS = 60


class Worker:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        worker_id: str | None = None,
    ) -> None:
        self.settings = settings
        self.factory = session_factory
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.started_at = datetime.now(UTC)
        self.running: set[asyncio.Task[None]] = set()

    def _system(self) -> AsyncSession:
        return self.factory(info=tenancy.scope_info(tenancy.SYSTEM))

    async def run(self, stop: asyncio.Event) -> None:
        log.info("worker_started", worker_id=self.worker_id)
        beats = asyncio.create_task(self._beat_forever(stop))
        last_recover = 0.0
        loop = asyncio.get_running_loop()
        try:
            while not stop.is_set():
                if loop.time() - last_recover >= RECOVER_SECONDS:
                    last_recover = loop.time()
                    await self._recover()
                await self._schedule()
                while len(self.running) < self.settings.worker_concurrency:
                    job = await self._claim()
                    if job is None:
                        break
                    task = asyncio.create_task(self.execute(job))
                    self.running.add(task)
                    task.add_done_callback(self.running.discard)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), self.settings.worker_poll_seconds)
        finally:
            if self.running:
                log.info("worker_draining", running=len(self.running))
                await asyncio.gather(*self.running, return_exceptions=True)
            beats.cancel()
            async with self._system() as session:
                await queue.stop(session, self.worker_id)
            log.info("worker_stopped", worker_id=self.worker_id)

    async def run_once(self) -> int:
        """Roda tudo o que estiver na fila agora, um por vez (testes e linha de comando)."""
        done = 0
        await self._schedule()
        while (job := await self._claim()) is not None:
            await self.execute(job)
            done += 1
        return done

    async def _claim(self) -> Job | None:
        async with self._system() as session:
            return await queue.claim(session, self.worker_id)

    async def _schedule(self) -> None:
        """Agendamentos vencidos viram trabalhos na fila."""
        try:
            async with self._system() as session:
                if count := await enqueue_due(session):
                    log.info("schedules_enqueued", count=count)
        except Exception:
            log.exception("schedules_failed")

    async def _recover(self) -> None:
        async with self._system() as session:
            if count := await queue.recover_stale(session):
                log.warning("jobs_recovered", count=count)

    async def _beat_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                async with self._system() as session:
                    await queue.beat(session, self.worker_id, self.started_at)
            except Exception:
                log.exception("worker_heartbeat_failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), HEARTBEAT_SECONDS)

    async def execute(self, job: Job) -> None:
        handler = HANDLERS.get(job.kind)
        message: str | None = None
        retry = False
        result: dict[str, object] = {}
        if handler is None:
            message = f"Tipo de trabalho desconhecido: {job.kind}."
        else:
            scope = tenancy.scope_info(tenancy.organization(job.organization_id))
            try:
                async with self.factory(info=scope) as session:
                    result = await asyncio.wait_for(
                        handler(session, self.settings, job), self.settings.job_timeout_seconds
                    )
            except JobError as exc:
                message, retry = exc.message, exc.retry
            except (SourceUnavailableError, ConnectorError) as exc:
                message, retry = (
                    getattr(exc, "message", None) or "O banco de dados não respondeu.",
                    True,
                )
            except AppError as exc:
                message, retry = exc.message, exc.status_code >= 500
            except TimeoutError:
                minutes = self.settings.job_timeout_seconds // 60
                message, retry = f"Passou do tempo máximo ({minutes} min).", True
            except Exception:
                log.exception("job_crashed", job_id=str(job.id), kind=job.kind)
                message, retry = "Erro inesperado no robô.", True
        again = False
        async with self._system() as session:
            if message is None:
                await queue.succeed(session, job.id, result)
                log.info("job_succeeded", job_id=str(job.id), kind=job.kind)
            else:
                again = await queue.fail(session, job, message, retry=retry)
                log.warning(
                    "job_failed", job_id=str(job.id), kind=job.kind, retry=again, error=message
                )
        if message is not None and not again and (hook := ON_FAILURE.get(job.kind)):
            try:
                scope = tenancy.scope_info(tenancy.organization(job.organization_id))
                async with self.factory(info=scope) as session:
                    await hook(session, self.settings, job, message)
            except Exception:
                log.exception("job_failure_hook_failed", job_id=str(job.id), kind=job.kind)


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_engine(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows (ambiente local sem Docker)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    try:
        await Worker(settings, create_session_factory(engine)).run(stop)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
