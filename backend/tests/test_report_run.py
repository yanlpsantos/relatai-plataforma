"""Rodar relatórios salvos e modo desenvolvedor."""

import json
import time
from typing import Any

import anyio
import psycopg
import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.catalog.models import CatalogColumn
from app.organizations.models import Organization
from app.reports import service as report_service
from app.reports.progress import Tracker, _compact
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example
from tests.test_saved_reports import changed, folder

URL = "/api/v1/reports"


@pytest.fixture
async def admin(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def viewer(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="viewer")).email)


@pytest.fixture
async def report_id(client: AsyncClient, admin: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    response = await client.post(
        URL,
        json={
            "name": "Ativos por departamento",
            "category_id": await folder(client, admin),
            "definition": example(source),
        },
        headers=auth_header(admin),
    )
    assert response.status_code == 201, response.text
    result: str = response.json()["id"]
    return result


async def run(client: AsyncClient, token: str, report_id: str, **body: Any) -> Any:
    return await client.post(f"{URL}/{report_id}/run", json=body, headers=auth_header(token))


def totals(report: dict[str, Any]) -> list[str]:
    return [total["cell"]["text"] for total in report["body"][1]["totals"]]


async def test_viewer_runs_the_saved_report(
    client: AsyncClient, session: AsyncSession, viewer: str, report_id: str
) -> None:
    questions = await client.get(f"{URL}/{report_id}/parameters", headers=auth_header(viewer))
    assert questions.status_code == 200
    assert [(q["key"], q["label"], q["required"], q["default"]) for q in questions.json()] == [
        ("admitidos_desde", "Admitidos a partir de", False, None)
    ]

    response = await run(client, viewer, report_id)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["report"] == {"id": report_id, "name": "Ativos por departamento", "version": 1}
    assert report["debug"] is None
    assert totals(report) == ["501", "R$ 2.696.711,16"]

    answered = await run(client, viewer, report_id, values={"admitidos_desde": "2024-01-01"})
    assert int(answered.json()["body"][1]["totals"][0]["cell"]["value"]) < 501

    events = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.action == "report.run").order_by(AuditLog.occurred_at)
        )
    )
    assert [e.details["answered"] for e in events] == [[], ["admitidos_desde"]]
    first = events[0].details
    assert (first["name"], first["version"], first["debug"]) == (
        "Ativos por departamento",
        1,
        False,
    )
    assert first["datasets"] == {"colaboradores": {"shown": 501, "total": 501}}
    assert "2024-01-01" not in str(events[1].details)  # os valores das respostas não ficam


async def test_developer_mode(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin: str,
    viewer: str,
    report_id: str,
) -> None:
    denied = await run(client, viewer, report_id, debug=True)
    assert denied.status_code == 403

    developer = await login(client, (await make_user(role="developer")).email)
    response = await run(
        client, developer, report_id, debug=True, values={"admitidos_desde": "2020-01-01"}
    )
    assert response.status_code == 200, response.text
    [dataset] = response.json()["debug"]
    assert (dataset["dataset"], dataset["data_source"], dataset["dialect"]) == (
        "colaboradores",
        "RH postgresql",
        "postgresql",
    )
    assert [q["kind"] for q in dataset["queries"]] == ["detail", "group_totals_1", "report_totals"]
    detail = dataset["queries"][0]
    assert "LEFT OUTER JOIN hr.departments" in detail["sql"]
    # Os valores usados de verdade nesta execução.
    assert {"name": "p_admitidos_desde", "value": "2020-01-01"} in detail["params"]
    assert {"name": "param_1", "value": "ACTIVE"} in detail["params"]
    assert all(q["duration_ms"] is not None and q["duration_ms"] >= 0 for q in dataset["queries"])
    assert dataset["rows_fetched"] == dataset["total_rows"] < 501
    # Sem um limite escolhido no relatório, a tela vai até o teto dela (50.000).
    assert (dataset["truncated"], dataset["row_limit"]) == (False, 50_000)

    event = await session.scalar(
        select(AuditLog).where(
            AuditLog.action == "report.run", AuditLog.details["debug"].as_boolean()
        )
    )
    assert event is not None

    # Na pré-visualização de documento não salvo também.
    opened = (await client.get(f"{URL}/{report_id}", headers=auth_header(admin))).json()
    preview = await client.post(
        f"{URL}/preview",
        json={"definition": opened["definition"], "debug": True},
        headers=auth_header(admin),
    )
    assert preview.json()["debug"][0]["total_rows"] == 501
    analyst = await login(client, (await make_user(role="analyst")).email)
    preview = await client.post(
        f"{URL}/preview",
        json={"definition": opened["definition"], "debug": True},
        headers=auth_header(analyst),
    )
    assert preview.status_code == 403


async def test_versions_and_screen_limit(
    client: AsyncClient,
    admin: str,
    viewer: str,
    report_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = (await client.get(f"{URL}/{report_id}", headers=auth_header(admin))).json()
    saved = await client.post(
        f"{URL}/{report_id}/versions",
        json={"definition": changed(opened["definition"]), "base_version": 1},
        headers=auth_header(admin),
    )
    assert saved.status_code == 201
    current = (await run(client, viewer, report_id)).json()
    assert (current["report"]["version"], totals(current)[0]) == (2, "528")  # ativos + afastados
    old = (await run(client, viewer, report_id, version=1)).json()
    assert (old["report"]["version"], totals(old)[0]) == (1, "501")
    missing = await run(client, viewer, report_id, version=9)
    assert missing.status_code == 404

    monkeypatch.setattr(report_service, "SCREEN_MAX_ROWS", 10)
    table = (await run(client, viewer, report_id)).json()["body"][1]
    assert (table["shown"], table["total"]) == (10, 528)
    assert table["notice"].startswith("Mostrando 10 de 528 registros.")


async def test_needs_adjustment_and_bad_answers(
    client: AsyncClient, session: AsyncSession, admin: str, viewer: str, report_id: str
) -> None:
    bad = await run(client, viewer, report_id, values={"admitidos_desde": "ontem"})
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "invalid_parameters")

    # O TI esconde o salário depois que o relatório foi salvo: ele não roda mais.
    await session.execute(
        update(CatalogColumn).where(CatalogColumn.name == "salary").values(enabled=False)
    )
    await session.flush()
    for token, advice in (
        (viewer, "Peça a quem edita os relatórios."),
        (admin, "Abra o relatório para corrigir."),
    ):
        response = await run(client, token, report_id)
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "needs_adjustment"
        assert error["message"] == (
            "Este relatório precisa de ajustes antes de rodar: O campo Salário mensal "
            f"(Colaboradores) está marcado para não ser usado nos relatórios. {advice}"
        )
        assert error["details"][0]["path"] == "data.datasets[0].fields[6].ref.column"


async def test_other_organizations(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin: str,
    report_id: str,
) -> None:
    other = Organization(name="Concorrente", slug="concorrente-rodar")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    assert (await run(client, outsider, report_id)).status_code == 404
    assert (
        await client.get(f"{URL}/{report_id}/parameters", headers=auth_header(outsider))
    ).status_code == 404


# --- Andamento (tela de carregamento) -----------------------------------------------------------

NDJSON = {"Accept": "application/x-ndjson"}


def events(response: Any) -> list[dict[str, Any]]:
    return [json.loads(line) for line in response.text.splitlines() if line]


async def test_progress_then_the_same_report(
    client: AsyncClient, admin: str, report_id: str
) -> None:
    plain = (await run(client, admin, report_id)).json()
    response = await client.post(
        f"{URL}/{report_id}/run", json={}, headers={**auth_header(admin), **NDJSON}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    lines = events(response)
    progress = [line for line in lines if line["type"] == "progress"]
    stages = [line["stage"] for line in progress]
    # As etapas reais, nesta ordem: conferir, contar, ler (lote a lote), totais, montar.
    assert stages[0] == "checking"
    assert stages[1] == "counting"
    assert "reading" in stages and "totals" in stages
    assert stages[-1] == "building"
    assert stages.index("totals") > stages.index("reading") > stages.index("counting")
    percents = [line["percent"] for line in progress]
    assert percents == sorted(percents) and percents[-1] < 100
    # Depois de contar, o andamento sabe quantos registros são; a leitura vai até o fim.
    reading = [line for line in progress if line["stage"] == "reading"]
    assert reading[0]["records"] == plain["body"][1]["total"]
    assert reading[-1]["done"] == reading[-1]["total"] == plain["body"][1]["shown"]
    # Por fim, o mesmo relatório da resposta comum, com as linhas no formato enxuto da tela
    # (só os textos das células).
    result = lines[-1]
    assert result["type"] == "result"
    for key in ("header", "footer", "parameters"):
        assert result["report"][key] == plain[key]
    table, expected = result["report"]["body"][1], plain["body"][1]
    assert table["items"] == _compact(expected["items"])[0]
    assert {k: v for k, v in table.items() if k != "items"} == {
        k: v for k, v in expected.items() if k != "items"
    }


async def test_progress_reports_errors_in_the_stream(
    client: AsyncClient, admin: str, report_id: str
) -> None:
    response = await client.post(
        f"{URL}/{report_id}/run",
        json={"values": {"admitidos_desde": "ontem"}},
        headers={**auth_header(admin), **NDJSON},
    )
    assert response.status_code == 200
    last = events(response)[-1]
    assert last["type"] == "error"
    assert last["status"] == 422
    assert last["error"]["code"] == "invalid_parameters"
    # Sem permissão ou sem login, o erro vem antes (resposta comum).
    denied = await client.post(f"{URL}/{report_id}/run", json={}, headers=NDJSON)
    assert denied.status_code == 401


async def test_preview_progress(client: AsyncClient, admin: str, hr_demo: dict[str, Any]) -> None:
    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    response = await client.post(
        f"{URL}/preview",
        json={"definition": example(source), "values": {}},
        headers={**auth_header(admin), **NDJSON},
    )
    lines = events(response)
    assert [line["stage"] for line in lines[:2]] == ["checking", "counting"]
    assert lines[-1]["type"] == "result"
    assert lines[-1]["report"]["report"] is None


async def test_large_report_comes_in_parts(
    client: AsyncClient, admin: str, report_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Partes pequenas para o teste: a tabela (agrupada) chega em várias partes, e juntas dão o
    # mesmo relatório.
    from app.reports import progress

    monkeypatch.setattr(progress, "PART_ROWS", 5)
    plain = (await run(client, admin, report_id)).json()
    response = await client.post(
        f"{URL}/{report_id}/run", json={}, headers={**auth_header(admin), **NDJSON}
    )
    lines = events(response)
    kinds = [line["type"] for line in lines if line["type"] != "progress"]
    assert kinds[0] == "result" and kinds[-1] == "done"
    assert kinds.count("part") > 1
    result = next(line for line in lines if line["type"] == "result")
    shown = plain["body"][1]["shown"]
    assert result["parts"] == [{"region": "body", "index": 1, "rows": shown}]
    assert result["report"]["body"][1]["items"] == []
    parts = [line for line in lines if line["type"] == "part"]
    assert sum(part["rows"] for part in parts) == shown
    joined = [item for part in parts for item in part["items"]]
    assert joined == _compact(plain["body"][1]["items"])[0]


async def test_cancel_stops_the_query_in_the_database(hr_demo: dict[str, Any]) -> None:
    # “Cancelar” na tela: o PostgreSQL interrompe a consulta em andamento (sem esperar o fim).
    tracker = Tracker(lambda _: None)
    outcome: dict[str, Any] = {}

    def slow_query() -> None:
        with psycopg.connect(
            host=hr_demo["host"],
            port=hr_demo["port"],
            dbname=hr_demo["database"],
            user=hr_demo["username"],
            password=hr_demo["password"],
        ) as conn:
            tracker.watch(conn)
            started = time.perf_counter()
            try:
                conn.execute("select pg_sleep(20)")
            except psycopg.errors.QueryCanceled:
                outcome["canceled_after"] = time.perf_counter() - started
            finally:
                tracker.watch(None)

    async with anyio.create_task_group() as group:
        group.start_soon(anyio.to_thread.run_sync, slow_query)
        await anyio.sleep(0.5)
        tracker.cancel_queries()
    assert outcome["canceled_after"] < 5


def test_cancel_skips_drivers_that_cannot() -> None:
    class MySqlLike:  # sem como interromper: a consulta termina sozinha
        pass

    class PostgresLike:
        canceled = False

        def cancel_safe(self) -> None:
            self.canceled = True

    tracker = Tracker(lambda _: None)
    mysql, postgres = MySqlLike(), PostgresLike()
    tracker.watch(mysql)
    tracker.watch(postgres)
    tracker.cancel_queries()
    assert postgres.canceled
