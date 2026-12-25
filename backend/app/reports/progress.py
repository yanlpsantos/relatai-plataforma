"""Andamento da geração de um relatório, para a tela de carregamento.

Quem chama `/run` ou `/preview` com `Accept: application/x-ndjson` recebe, linha a linha (NDJSON),
o andamento real e, no fim, o relatório pronto (ou o erro):

    {"type": "progress", "stage": "reading", "percent": 47, "dataset": 1, "datasets": 1,
     "done": 500, "total": 1000, "records": 1843200}
    {"type": "result", "report": {...}}
    {"type": "error", "status": 422, "error": {"code": "...", "message": "..."}}

Etapas: `checking` (conferir o relatório), e por conjunto de dados `counting` (contar os
registros: o banco diz quantos são), `reading` (ler as linhas, lote a lote: `done` de `total`),
`totals` (subtotais e total geral); por fim `building` (montar o relatório). A porcentagem vem
dessas etapas — nada é inventado: quando o banco está trabalhando numa consulta, ela fica parada
na etapa até ele responder.
"""

import json
import math
import threading
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import anyio
import structlog
from fastapi import Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, AuthenticationError, error_body
from app.db import tenancy
from app.reports.rendered import RenderedReport
from app.users.models import User

Stage = Literal["checking", "counting", "reading", "totals", "building"]
NDJSON = "application/x-ndjson"

# Faixas da barra (em %): conferir até 5; os conjuntos de dados dividem 5–80 (em cada um: contar
# até 15% da faixa, ler 15–80% conforme as linhas chegam, totais 80–100%); montar 80–85; a tela
# recebe as partes de 85 a 100 (“Recebendo os registros”).
_CHECKING, _DATASETS_END, _BUILDING = 5, 80, 82
_IN_DATASET = {"counting": 0.0, "reading": 0.15, "totals": 0.8}

logger = structlog.get_logger(__name__)

# Chamado da thread do conector: (etapa, linhas lidas, linhas esperadas, registros que atendem).
ThreadProgress = Callable[[str, int | None, int | None, int | None], None]


@dataclass
class Tracker:
    """Conta o andamento e manda cada passo para quem está ouvindo (`emit`)."""

    emit: Callable[[dict[str, Any]], None]
    datasets: int = 1
    # Conexões do driver com consulta em andamento (para “Cancelar”).
    _open: set[Any] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    dataset: int = 0  # 0, 1, … (o conjunto da vez)
    records: int | None = None
    _last: dict[str, Any] = field(default_factory=dict)

    def _percent(self, stage: Stage, done: int | None, total: int | None) -> int:
        if stage == "checking":
            return 1
        if stage == "building":
            return _BUILDING
        span = (_DATASETS_END - _CHECKING) / max(self.datasets, 1)
        start = _CHECKING + span * self.dataset
        within = _IN_DATASET[stage]
        if stage == "reading" and total:
            within += 0.65 * min(1.0, (done or 0) / total)
        return math.floor(start + span * within)

    def stage(
        self,
        stage: Stage,
        *,
        done: int | None = None,
        total: int | None = None,
        records: int | None = None,
    ) -> None:
        if records is not None:
            self.records = records
        event = {
            "type": "progress",
            "stage": stage,
            "percent": self._percent(stage, done, total),
            "dataset": self.dataset + 1,
            "datasets": self.datasets,
            "done": done,
            "total": total,
            "records": self.records if stage != "checking" else None,
        }
        if event != self._last:
            self._last = event
            self.emit(event)

    def start_dataset(self, index: int, count: int) -> None:
        self.dataset, self.datasets, self.records = index, count, None

    def watch(self, connection: Any) -> None:
        """Chamado da thread do conector: a conexão aberta, ou `None` quando fecha."""
        with self._lock:
            if connection is None:
                self._open.clear()
            else:
                self._open.add(connection)

    def cancel_queries(self) -> None:
        """Quem pediu desistiu: pede ao banco para interromper a consulta em andamento.

        PostgreSQL (psycopg) e Oracle (oracledb) sabem interromper; nos outros (SQL Server,
        MySQL, MariaDB) a consulta termina sozinha no banco (dentro do tempo máximo) e o resultado
        é descartado."""
        with self._lock:
            connections = list(self._open)
        for connection in connections:
            cancel = getattr(connection, "cancel_safe", None) or (
                connection.cancel if type(connection).__module__.startswith("oracledb") else None
            )
            if cancel is None:
                continue
            try:
                cancel()
            except Exception:  # o banco pode já ter terminado; nada a fazer
                logger.info("report_cancel_failed", exc_info=True)

    def for_thread(self) -> ThreadProgress:
        """O mesmo, chamado de dentro da thread do conector (volta ao laço de eventos)."""

        def report(stage: str, done: int | None, total: int | None, records: int | None) -> None:
            anyio.from_thread.run_sync(
                lambda: self.stage(stage, done=done, total=total, records=records)  # type: ignore[arg-type]
            )

        return report


async def reload_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    """O usuário na sessão própria do trabalho (a da rota já pode ter fechado)."""
    user = await session.get(User, user_id)
    if user is None:
        raise AuthenticationError()
    return user


def wants_progress(request: Request) -> bool:
    return NDJSON in request.headers.get("accept", "")


# Relatório grande vai em partes, para a tela mostrar “Recebendo os registros: X de Y”.
PART_ROWS = 2000


def _compact(items: list[Any]) -> tuple[list[Any], int]:
    """Itens da tabela no formato enxuto da tela: cada linha vira a lista dos textos das células
    (sem o valor original, que a tela não usa). Devolve também quantas linhas há."""
    out: list[Any] = []
    rows = 0
    for item in items:
        if item["type"] == "row":
            out.append([cell["text"] for cell in item["cells"]])
            rows += 1
        else:
            inner, count = _compact(item["items"])
            out.append({**item, "items": inner})
            rows += count
    return out, rows


def _chunks(items: list[Any], size: int) -> list[tuple[list[Any], int]]:
    """Itens de cima (linhas ou grupos inteiros) em partes de ~`size` linhas."""
    parts: list[tuple[list[Any], int]] = []
    current: list[Any] = []
    rows = 0
    for item in items:
        current.append(item)
        rows += 1 if isinstance(item, list) else _compact_rows(item)
        if rows >= size:
            parts.append((current, rows))
            current, rows = [], 0
    if current:
        parts.append((current, rows))
    return parts


def _compact_rows(item: Any) -> int:
    if isinstance(item, list):
        return 1
    if "items" in item:
        return sum(_compact_rows(inner) for inner in item["items"])
    return 1  # ficha


def result_events(report: RenderedReport) -> list[dict[str, Any]]:
    """O relatório pronto: pequeno, numa linha só; grande, o esqueleto e depois as partes.

    `{"type": "result", "report": ..., "parts": [{"region", "index", "rows"}]}`, seguido de
    `{"type": "part", "region", "index", "items"|"records": [...], "rows": n}` e `{"type": "done"}`.
    """
    data = report.model_dump(mode="json")
    pending: list[dict[str, Any]] = []
    for region in ("header", "body", "footer"):
        for index, block in enumerate(data[region]):
            if block["type"] == "data_table":
                key = "items"
                block["items"], rows = _compact(block["items"])
            elif block["type"] == "record_section":
                key, rows = "records", len(block["records"])
            else:
                continue
            if rows > PART_ROWS:
                pending.append(
                    {"region": region, "index": index, "key": key, "rows": rows, "all": block[key]}
                )
                block[key] = []
    if not pending:
        return [{"type": "result", "report": data}]
    events: list[dict[str, Any]] = [
        {
            "type": "result",
            "report": data,
            "parts": [
                {"region": part["region"], "index": part["index"], "rows": part["rows"]}
                for part in pending
            ],
        }
    ]
    for part in pending:
        for chunk, rows in _chunks(part["all"], PART_ROWS):
            events.append(
                {
                    "type": "part",
                    "region": part["region"],
                    "index": part["index"],
                    part["key"]: chunk,
                    "rows": rows,
                }
            )
    events.append({"type": "done"})
    return events


def progress_response(
    request: Request,
    work: Callable[[AsyncSession, Tracker], Awaitable[RenderedReport]],
) -> StreamingResponse:
    """Roda `work` mandando o andamento e, no fim, o relatório (ou o erro), linha a linha.

    O trabalho usa uma sessão de banco própria: a resposta continua depois que a rota volta.
    """
    factory = request.app.state.session_factory
    # A sessão própria vê só a organização de quem pediu (ver app/db/tenancy.py).
    scope = tenancy.scope_info(tenancy.organization(request.state.organization_id))

    async def lines() -> Any:
        send, receive = anyio.create_memory_object_stream[dict[str, Any]](math.inf)
        tracker = Tracker(send.send_nowait)

        async def produce() -> None:
            async with send:
                try:
                    async with factory(info=scope) as session:
                        report = await work(session, tracker)
                    for event in result_events(report):
                        await send.send(event)
                except AppError as exc:
                    body = error_body(exc.code, exc.message, exc.details)
                    await send.send({"type": "error", "status": exc.status_code, **body})
                except Exception:
                    logger.exception("report_progress_failed")
                    body = error_body("internal_error", "Erro inesperado ao gerar o relatório.")
                    await send.send({"type": "error", "status": 500, **body})

        async with anyio.create_task_group() as group:
            group.start_soon(produce)
            try:
                async with receive:
                    async for event in receive:
                        yield json.dumps(event, ensure_ascii=False, default=str) + "\n"
            except BaseException:
                # Quem pediu fechou a conexão (“Cancelar” na tela): o banco para a consulta, se
                # souber, e o trabalho é cancelado.
                tracker.cancel_queries()
                group.cancel_scope.cancel()
                raise

    return StreamingResponse(
        lines(),
        media_type=NDJSON,
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
