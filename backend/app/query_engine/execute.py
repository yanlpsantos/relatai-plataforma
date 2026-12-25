"""Roda as consultas compiladas no banco do cliente (síncrono; o serviço chama em thread)."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection

from app.connectors.base import DatabaseConnector
from app.connectors.session import open_connection
from app.query_engine.compiler import CompiledDataset

FETCH_BATCH = 500


@dataclass(frozen=True)
class DatasetRows:
    rows: list[tuple[Any, ...]]  # na ordem de `CompiledDataset.columns`
    truncated: bool  # havia mais linhas que o limite
    total_rows: int  # quantidade de registros, mesmo quando as linhas foram cortadas
    # Totais por grupo, por nível: cada linha traz os valores do agrupamento e os totais.
    group_totals: list[list[tuple[Any, ...]]]
    report_totals: tuple[Any, ...] | None  # None quando o relatório não pede total geral
    # Tempo de cada consulta em ms (detail, group_totals_<nível>, report_totals), para o
    # modo desenvolvedor.
    timings: dict[str, float]


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


# Andamento (tela de carregamento): (etapa, linhas lidas, linhas esperadas, registros).
Progress = Callable[[str, int | None, int | None, int | None], None]


def _quiet(stage: str, done: int | None, total: int | None, records: int | None) -> None:
    return None


# Avisada da conexão do driver aberta (e de `None` ao fechar), para cancelar a consulta em
# andamento quando quem pediu desiste (tela de carregamento → “Cancelar”).
Watch = Callable[[Any], None]


def run_dataset(
    connector: DatabaseConnector,
    compiled: CompiledDataset,
    progress: Progress | None = None,
    watch: Watch | None = None,
) -> DatasetRows:
    """Linhas (até o limite, lidas em lotes) e totais, na mesma conexão somente leitura."""
    report = progress or _quiet
    timings: dict[str, float] = {}
    with open_connection(connector) as conn:
        if watch:
            watch(conn.connection.dbapi_connection)
        try:
            return _run(conn, compiled, report, timings)
        finally:
            if watch:
                watch(None)


def _run(
    conn: Connection, compiled: CompiledDataset, report: Progress, timings: dict[str, float]
) -> DatasetRows:
    """Primeiro a contagem (e o total geral): assim o andamento já sabe quantos registros são."""
    report("counting", None, None, None)
    started = time.perf_counter()
    count, *totals = tuple(conn.execute(compiled.report_totals).one())
    timings["report_totals"] = _ms(started)
    records = int(count)
    expected = min(records, compiled.limit)
    report("reading", 0, expected, records)
    started = time.perf_counter()
    result = conn.execute(compiled.detail)
    rows: list[tuple[Any, ...]] = []
    while len(rows) <= compiled.limit:
        batch = result.fetchmany(FETCH_BATCH)
        if not batch:
            break
        rows.extend(tuple(row) for row in batch)
        report("reading", min(len(rows), expected), expected, records)
    result.close()
    timings["detail"] = _ms(started)
    truncated = len(rows) > compiled.limit
    group_totals = []
    if compiled.group_totals:
        report("totals", None, None, records)
    for level, query in enumerate(compiled.group_totals, start=1):
        started = time.perf_counter()
        group_totals.append([tuple(row) for row in conn.execute(query)])
        timings[f"group_totals_{level}"] = _ms(started)
    return DatasetRows(
        rows=rows[: compiled.limit],
        truncated=truncated,
        total_rows=int(count),
        group_totals=group_totals,
        report_totals=tuple(totals) if compiled.report_aggregates else None,
        timings=timings,
    )
