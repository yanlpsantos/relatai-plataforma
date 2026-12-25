"""Agendamentos — quando rodam, as respostas do dia, a tela e o robô."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.jobs.models import Job
from app.jobs.worker import Worker
from app.reports.definition import ReportDefinition
from app.reports.parameters import TIMEZONE
from app.schedules.answers import schedule_values
from app.schedules.models import ReportSchedule
from app.schedules.service import enqueue_due
from app.schedules.timing import describe, next_run, upcoming
from app.users.models import User
from tests.conftest import UserFactory, auth_header, login
from tests.test_report_definition import admin_token, example, source_id  # noqa: F401
from tests.test_saved_reports import create

URL = "/api/v1/schedules"


def brt(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=TIMEZONE)


# --- Quando ---------------------------------------------------------------------------------------


def test_proximo_horario() -> None:
    # Quarta, 07/10/2026, 09:00 em Brasília.
    now = brt(2026, 10, 7, 9, 0)
    assert next_run("daily", [], None, "08:00", now) == brt(2026, 10, 8, 8, 0)
    assert next_run("daily", [], None, "10:30", now) == brt(2026, 10, 7, 10, 30)
    # Segundas e sextas.
    assert next_run("weekly", [0, 4], None, "08:00", now) == brt(2026, 10, 9, 8, 0)
    # Dia 31: nos meses mais curtos, o último dia.
    runs = upcoming("monthly", [], 31, "07:00", now, count=3)
    assert runs == [brt(2026, 10, 31, 7, 0), brt(2026, 11, 30, 7, 0), brt(2026, 12, 31, 7, 0)]
    feb = next_run("monthly", [], 30, "07:00", brt(2027, 2, 1, 0, 0))
    assert feb == brt(2027, 2, 28, 7, 0)
    # Sempre em UTC (o banco guarda assim).
    assert next_run("daily", [], None, "08:00", now).tzinfo == UTC


def test_frases() -> None:
    assert describe("daily", [], None, "08:00") == "Todo dia às 08:00"
    assert describe("weekly", [0, 1, 2, 3, 4], None, "07:30") == "De segunda a sexta às 07:30"
    assert describe("weekly", [0, 2], None, "08:00") == "Segundas e quartas às 08:00"
    assert describe("weekly", [4, 0, 2], None, "08:00") == "Segundas, quartas e sextas às 08:00"
    assert describe("monthly", [], 1, "08:00") == "Todo dia 1º às 08:00"
    assert describe("monthly", [], 31, "08:00") == "Todo dia 31 (ou o último dia do mês) às 08:00"


def test_respostas_do_dia() -> None:
    definition = ReportDefinition.model_validate(example(str(uuid.uuid4())))
    answers = {"admitidos_desde": {"relative": "previous_month_start"}}
    assert schedule_values(definition, answers, date(2026, 11, 1)) == {
        "admitidos_desde": "2026-10-01"
    }
    assert schedule_values(
        definition, {"admitidos_desde": {"value": "2020-01-31"}}, date.today()
    ) == {"admitidos_desde": "2020-01-31"}


# --- Tela -----------------------------------------------------------------------------------------


@pytest.fixture
async def report_id(client: AsyncClient, admin_token: str, source_id: str) -> str:  # noqa: F811
    response = await create(client, admin_token, example(source_id))
    assert response.status_code == 201, response.text
    report: str = response.json()["id"]
    return report


def body(report_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "report_id": report_id,
        "frequency": "weekly",
        "weekdays": [4, 0],
        "time_of_day": "08:00",
        "formats": ["excel", "pdf"],
        "answers": {"admitidos_desde": {"relative": "previous_month_start"}},
        "recipients": ["rh@empresa.com.br"],
        "subject": "{relatorio} — {data}",
        "body": "Olá,\n\nSegue o relatório de {mes_anterior}.\n\n{remetente}",
        **extra,
    }


async def test_criar_ver_mudar_pausar_e_excluir(
    client: AsyncClient,
    admin_token: str,  # noqa: F811
    report_id: str,
    make_user: UserFactory,
) -> None:
    headers = auth_header(admin_token)
    created = await client.post(URL, json=body(report_id), headers=headers)
    assert created.status_code == 201, created.text
    schedule = created.json()
    assert schedule["description"] == "Segundas e sextas às 08:00"
    assert (schedule["weekdays"], schedule["formats"]) == ([0, 4], ["pdf", "excel"])
    assert schedule["answers"] == {"admitidos_desde": {"relative": "previous_month_start"}}
    assert schedule["report"]["name"] == "Colaboradores ativos por departamento"
    assert schedule["report"]["folder"] == "Testes"
    assert schedule["active"] and schedule["can_edit"] and schedule["last_run"] is None
    next_at = datetime.fromisoformat(schedule["next_run_at"]).astimezone(TIMEZONE)
    assert next_at.weekday() in (0, 4) and next_at.strftime("%H:%M") == "08:00"
    path = f"{URL}/{schedule['id']}"

    # Outro analista vê, mas não muda; o administrador muda.
    other = await login(client, (await make_user(role="analyst")).email)
    listed = (await client.get(URL, headers=auth_header(other))).json()
    assert [s["id"] for s in listed] == [schedule["id"]] and listed[0]["can_edit"] is False
    denied = await client.put(path, json=body(report_id), headers=auth_header(other))
    assert denied.status_code == 403
    changed = await client.put(
        path,
        json=body(report_id, frequency="monthly", month_day=1, formats=["pdf"], answers={}),
        headers=headers,
    )
    assert changed.json()["description"] == "Todo dia 1º às 08:00"
    assert changed.json()["weekdays"] == [] and changed.json()["answers"] == {}

    paused = (await client.post(f"{path}/pause", headers=headers)).json()
    assert (paused["active"], paused["next_run_at"]) == (False, None)
    resumed = (await client.post(f"{path}/resume", headers=headers)).json()
    assert resumed["active"] and resumed["next_run_at"] is not None

    assert (await client.delete(path, headers=headers)).status_code == 204
    assert (await client.get(path, headers=headers)).status_code == 404


async def test_conferencias_ao_salvar(
    client: AsyncClient,
    admin_token: str,  # noqa: F811
    report_id: str,
    make_user: UserFactory,
) -> None:
    headers = auth_header(admin_token)
    no_days = await client.post(URL, json=body(report_id, weekdays=[]), headers=headers)
    assert no_days.status_code == 422
    bad_time = await client.post(URL, json=body(report_id, time_of_day="25:00"), headers=headers)
    assert bad_time.status_code == 422
    unknown = await client.post(
        URL, json=body(report_id, answers={"nada": {"value": "x"}}), headers=headers
    )
    assert unknown.json()["error"]["details"] == [
        {"path": "nada", "message": "O relatório não tem a pergunta “nada”."}
    ]
    wrong = await client.post(
        URL, json=body(report_id, answers={"admitidos_desde": {"value": "ontem"}}), headers=headers
    )
    assert wrong.json()["error"]["code"] == "invalid_answers"
    missing = await client.post(URL, json=body(str(uuid.uuid4())), headers=headers)
    assert missing.status_code == 404
    preview = await client.post(
        f"{URL}/preview",
        json={"frequency": "weekly", "weekdays": [0, 1, 2, 3, 4], "time_of_day": "07:30"},
        headers=headers,
    )
    assert preview.json()["description"] == "De segunda a sexta às 07:30"
    assert len(preview.json()["next_runs"]) == 3

    viewer = await login(client, (await make_user(role="viewer")).email)
    assert (await client.get(URL, headers=auth_header(viewer))).status_code == 403


async def test_o_robo_roda_o_que_venceu(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    admin_token: str,  # noqa: F811
    report_id: str,
) -> None:
    headers = auth_header(admin_token)
    schedule = (await client.post(URL, json=body(report_id), headers=headers)).json()
    long_ago = datetime.now(UTC) - timedelta(days=3)
    await session.execute(
        update(ReportSchedule)
        .where(ReportSchedule.id == uuid.UUID(schedule["id"]))
        .values(next_run_at=long_ago)
    )
    await session.commit()

    worker = Worker(settings, session_factory, worker_id="robo-teste")
    assert await worker.run_once() == 1  # o que passou roda uma vez só
    stored = await session.get(ReportSchedule, uuid.UUID(schedule["id"]), populate_existing=True)
    assert stored is not None and stored.next_run_at is not None
    assert stored.next_run_at > datetime.now(UTC)
    job = await session.get(Job, stored.last_job_id)
    assert job is not None and job.kind == "schedule.run" and job.status == "succeeded"
    assert job.result is not None
    assert [f["filename"].rsplit(".", 1)[1] for f in job.result["files"]] == ["pdf", "xlsx"]
    listed = (await client.get(f"{URL}/{schedule['id']}", headers=headers)).json()
    assert listed["last_run"]["status"] == "sending"  # gerado; o e-mail está na caixa de saída
    assert await worker.run_once() == 0  # nada mais venceu


async def test_quem_criou_foi_desativado(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, report_id: str
) -> None:
    analyst = await make_user(role="analyst")
    token = await login(client, analyst.email)
    schedule = (await client.post(URL, json=body(report_id), headers=auth_header(token))).json()
    await session.execute(update(User).where(User.id == analyst.id).values(is_active=False))
    await session.execute(
        update(ReportSchedule).values(next_run_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await session.commit()

    assert await enqueue_due(session) == 0
    paused = await session.scalar(
        select(ReportSchedule)
        .where(ReportSchedule.id == uuid.UUID(schedule["id"]))
        .execution_options(populate_existing=True)
    )
    assert paused is not None and paused.active is False and paused.next_run_at is None
    assert paused.paused_reason is not None and paused.paused_reason.startswith(
        "Quem criou o agendamento foi desativado"
    )
    admin = await login(client, (await make_user()).email)
    refused = await client.post(f"{URL}/{schedule['id']}/resume", headers=auth_header(admin))
    assert refused.json()["error"]["code"] == "creator_inactive"


# --- E-mail ---------------------------------------------------------------------------------------


def test_campos_do_email() -> None:
    from app.schedules.message import context, fill, outside_domains, paragraphs, unknown_fields

    values = context(
        report_name="Admitidos",
        report_code=7,
        creator="Ana Admin",
        now=datetime(2026, 11, 1, 11, 0, tzinfo=UTC),  # 08:00 em Brasília
    )
    text = "{codigo} {relatorio}: {mes_anterior} ({data} {hora}, {dia_da_semana}) — {remetente}"
    assert fill(text, values) == (
        "007 Admitidos: outubro de 2026 (01/11/2026 08:00, domingo) — Ana Admin"
    )
    assert unknown_fields("Olá {nome} e {relatorio}") == ["{nome}"]
    assert unknown_fields("chave {sem fechar") == ["{…} (chave sem fechar)"]
    assert paragraphs("Olá,\n\nlinha 1\nlinha 2\n\n\nfim") == [
        ["Olá,"],
        ["linha 1", "linha 2"],
        ["fim"],
    ]
    assert outside_domains(["a@empresa.com.br", "b@gmail.com"], ["empresa.com.br"]) == [
        "b@gmail.com"
    ]
    assert outside_domains(["b@gmail.com"], []) == []


async def test_conferencias_do_email(
    client: AsyncClient,
    admin_token: str,  # noqa: F811
    report_id: str,
) -> None:
    headers = auth_header(admin_token)

    async def problems(**extra: Any) -> list[dict[str, str]]:
        response = await client.post(URL, json=body(report_id, **extra), headers=headers)
        assert response.status_code == 422, response.text
        details: list[dict[str, str]] = response.json()["error"]["details"]
        return details

    assert await problems(recipients=["sem-arroba"]) == [
        {"path": "recipients", "message": "E-mail inválido: sem-arroba."}
    ]
    assert await problems(subject="Relatório de {nome}", body="") == [
        {"path": "subject", "message": "Campo desconhecido em o assunto: {nome}."},
        {"path": "body", "message": "Escreva o texto do e-mail."},
    ]

    # A empresa limita os domínios: e-mail de fora é recusado.
    saved = await client.put(
        "/api/v1/organization/email-domains",
        json={"domains": ["@Empresa.com.br", "empresa.com.br", " "]},
        headers=headers,
    )
    assert saved.json() == {"domains": ["empresa.com.br"]}
    assert await problems(recipients=["rh@empresa.com.br", "fora@gmail.com"]) == [
        {
            "path": "recipients",
            "message": "A empresa só permite enviar para empresa.com.br: fora@gmail.com.",
        }
    ]
    ok = await client.post(
        URL,
        json=body(report_id, recipients=[" RH@empresa.com.br", "rh@empresa.com.br"]),
        headers=headers,
    )
    assert ok.json()["recipients"] == ["rh@empresa.com.br"]
    invalid = await client.put(
        "/api/v1/organization/email-domains", json={"domains": ["não é domínio"]}, headers=headers
    )
    assert invalid.status_code == 422
    fields = (await client.get(f"{URL}/fields", headers=headers)).json()
    assert "mes_anterior" in fields and "relatorio" in fields


async def _run_and_send(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> Any:
    from app.mail.dispatcher import dispatch_pending
    from app.mail.sender import MemorySender

    worker = Worker(settings, session_factory, worker_id="robo-teste")
    await worker.run_once()
    sender = MemorySender()
    await dispatch_pending(session_factory, sender)
    return sender


async def test_envia_o_email_com_os_anexos(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    admin_token: str,  # noqa: F811
    report_id: str,
) -> None:
    from app.mail.models import EmailAttachment

    headers = auth_header(admin_token)
    schedule = (
        await client.post(
            URL,
            json=body(report_id, recipients=["rh@empresa.com.br", "chefe@empresa.com.br"]),
            headers=headers,
        )
    ).json()
    # “Enviar agora”: roda sem esperar o horário.
    ran = await client.post(f"{URL}/{schedule['id']}/run", headers=headers)
    assert ran.status_code == 200 and ran.json()["last_run"]["status"] == "queued"
    sender = await _run_and_send(session, session_factory, settings)

    [email] = sender.sent
    assert email.to == "rh@empresa.com.br, chefe@empresa.com.br"
    assert email.subject.startswith("Colaboradores ativos por departamento — ")
    assert "Segue o relatório de" in email.text and "Ana Admin" not in email.text
    assert [a.filename.rsplit(".", 1)[1] for a in email.attachments] == ["pdf", "xlsx"]
    assert email.attachments[0].content.startswith(b"%PDF")
    assert email.html is not None and "num agendamento criado por" in email.html
    # Os anexos não ficam guardados depois do envio.
    assert (await session.scalars(select(EmailAttachment))).all() == []

    runs = (await client.get(f"{URL}/{schedule['id']}/runs", headers=headers)).json()
    assert [(r["status"], r["manual"], r["recipients"]) for r in runs] == [("sent", True, 2)]
    # Os próximos horários não mudaram.
    again = (await client.get(f"{URL}/{schedule['id']}", headers=headers)).json()
    assert again["next_run_at"] == schedule["next_run_at"]


async def test_relatorio_vazio_e_falha_avisada(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    admin_token: str,  # noqa: F811
    report_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = auth_header(admin_token)
    # Admitidos “desde” uma data no futuro: nenhum registro.
    future = {"admitidos_desde": {"value": "2999-01-01"}}
    skip = (
        await client.post(
            URL, json=body(report_id, answers=future, empty_behavior="skip"), headers=headers
        )
    ).json()
    send = (await client.post(URL, json=body(report_id, answers=future), headers=headers)).json()
    for schedule in (skip, send):
        await client.post(f"{URL}/{schedule['id']}/run", headers=headers)
    sender = await _run_and_send(session, session_factory, settings)
    [email] = sender.sent  # só o que manda mesmo vazio
    assert "Desta vez o relatório não trouxe nenhum registro." in email.text
    skipped = (await client.get(f"{URL}/{skip['id']}/runs", headers=headers)).json()
    assert skipped[0]["status"] == "skipped"

    # Falha (ex.: arquivo grande demais para e-mail): quem criou é avisado por e-mail.
    monkeypatch.setattr(settings, "email_max_attachment_mb", 0)
    await client.put(f"{URL}/{send['id']}", json=body(report_id), headers=headers)
    await client.post(f"{URL}/{send['id']}/run", headers=headers)
    sender = await _run_and_send(session, session_factory, settings)
    [warning] = sender.sent
    assert warning.subject == "Um envio agendado do RelatAI não deu certo"
    assert "passaram de 0 MB, o limite do e-mail" in warning.text
    assert f"/agendamentos/{send['id']}" in warning.text
    failed = (await client.get(f"{URL}/{send['id']}/runs", headers=headers)).json()
    assert failed[0]["status"] == "failed" and "limite do e-mail" in failed[0]["detail"]
