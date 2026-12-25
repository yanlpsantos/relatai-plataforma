"""Conversas guardadas, propostas, aplicar (versão nova), recusar, conflito e desfazer."""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.copilot.fake import FakeProvider
from app.copilot.provider import AIResult, ToolCall
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_copilot_operations import blank, run
from tests.test_report_definition import example
from tests.test_saved_reports import create, save

URL = "/api/v1/copilot"


def title(text: str) -> AIResult:
    return AIResult(
        text=f"Troco o título para {text}.",
        tool_calls=(ToolCall("c1", "set_title", {"text": text}),),
    )


@pytest.fixture
async def admin(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def report(client: AsyncClient, admin: str, hr_demo: dict[str, Any]) -> dict[str, Any]:
    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    response = await create(client, admin, example(source))
    assert response.status_code == 201, response.text
    detail: dict[str, Any] = response.json()
    return detail


async def open_conversation(
    client: AsyncClient, token: str, report_id: str | None
) -> dict[str, Any]:
    response = await client.post(
        f"{URL}/conversations", json={"report_id": report_id}, headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def ask(
    client: AsyncClient,
    token: str,
    conversation: str,
    definition: dict[str, Any],
    base: int | None,
    message: str = "Mude o título",
) -> dict[str, Any]:
    response = await client.post(
        f"{URL}/conversations/{conversation}/messages",
        json={"message": message, "definition": definition, "base_version": base},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def decide(client: AsyncClient, token: str, proposal: str, action: str) -> Any:
    return await client.post(f"{URL}/proposals/{proposal}/{action}", headers=auth_header(token))


async def test_aplicar_cria_versao_do_copilot_e_desfazer_volta(
    app: FastAPI, client: AsyncClient, session: AsyncSession, admin: str, report: dict[str, Any]
) -> None:
    app.state.ai_provider = FakeProvider([title("Equipe")])
    conversation = await open_conversation(client, admin, report["id"])
    assert conversation["messages"] == []

    sent = await ask(client, admin, conversation["id"], report["definition"], 1)
    assert sent["question"]["content"] == "Mude o título"
    answer = sent["answer"]
    assert (answer["role"], answer["kind"], answer["content"]) == (
        "assistant",
        "proposal",
        "Troco o título para Equipe.",
    )
    proposal = answer["proposal"]
    assert proposal["status"] == "pending"
    assert proposal["summaries"] == ["Título do relatório: “Equipe”"]
    assert proposal["base_version"] == 1
    assert sent["definition"]["layout"]["body"][0]["content"] == [
        {"type": "text", "text": "Equipe"}
    ]
    assert sent["remaining_today"] == 19

    # Reabrir traz a mesma conversa, com as falas e a proposta.
    again = await open_conversation(client, admin, report["id"])
    assert again["id"] == conversation["id"]
    assert [(m["role"], m["kind"]) for m in again["messages"]] == [
        ("user", None),
        ("assistant", "proposal"),
    ]
    assert again["messages"][1]["proposal"]["id"] == proposal["id"]

    # Aplicar: versão 2, feita pelo Copilot, com o resumo na nota; auditada em nome da pessoa.
    applied = await decide(client, admin, proposal["id"], "apply")
    assert applied.status_code == 200, applied.text
    assert applied.json()["version"] == 2
    assert applied.json()["proposal"]["status"] == "applied"
    versions = (
        await client.get(f"/api/v1/reports/{report['id']}/versions", headers=auth_header(admin))
    ).json()
    newest = versions[0] if versions[0]["number"] == 2 else versions[-1]
    assert (newest["source"], newest["note"]) == (
        "copilot",
        "Copilot: Título do relatório: “Equipe”",
    )
    event = await session.scalar(
        select(AuditLog)
        .where(AuditLog.action == "report.version_saved")
        .order_by(AuditLog.id.desc())
        .limit(1)
    )
    assert event is not None and event.actor_type == "copilot"
    assert event.details["proposal_id"] == proposal["id"]

    closed = await decide(client, admin, proposal["id"], "apply")
    assert closed.status_code == 409
    assert closed.json()["error"] == {
        "code": "proposal_closed",
        "message": "Esta proposta já foi aplicada.",
        "request_id": closed.json()["error"]["request_id"],
    }

    # Desfazer: versão 3, igual à 1.
    undone = await decide(client, admin, proposal["id"], "undo")
    assert undone.status_code == 200, undone.text
    assert (undone.json()["version"], undone.json()["proposal"]["status"]) == (3, "undone")
    current = (
        await client.get(f"/api/v1/reports/{report['id']}", headers=auth_header(admin))
    ).json()
    assert current["definition"] == report["definition"]


async def test_conflito_quando_outra_versao_foi_salva(
    app: FastAPI, client: AsyncClient, admin: str, report: dict[str, Any]
) -> None:
    app.state.ai_provider = FakeProvider([title("Equipe")])
    conversation = await open_conversation(client, admin, report["id"])
    proposal = (await ask(client, admin, conversation["id"], report["definition"], 1))["answer"][
        "proposal"
    ]
    changed, _ = run(report["definition"], ("set_page", {"orientation": "landscape"}))
    assert (await save(client, admin, report["id"], changed, 1)).status_code == 201

    response = await decide(client, admin, proposal["id"], "apply")
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "proposal_conflict"
    assert error["message"].startswith("O relatório mudou depois desta proposta")
    reopened = await open_conversation(client, admin, report["id"])
    assert reopened["messages"][1]["proposal"]["status"] == "expired"


async def test_proposta_nova_vence_a_pendente_e_recusar(
    app: FastAPI, client: AsyncClient, admin: str, report: dict[str, Any]
) -> None:
    app.state.ai_provider = FakeProvider([title("Um"), title("Dois")])
    conversation = await open_conversation(client, admin, report["id"])
    first = (await ask(client, admin, conversation["id"], report["definition"], 1))["answer"]
    second = (await ask(client, admin, conversation["id"], report["definition"], 1))["answer"]
    response = await decide(client, admin, first["proposal"]["id"], "apply")
    assert response.status_code == 409
    assert response.json()["error"]["message"] == (
        "Esta proposta não vale mais. Peça de novo ao Copilot."
    )
    rejected = await decide(client, admin, second["proposal"]["id"], "reject")
    assert rejected.json()["proposal"]["status"] == "rejected"
    assert (await decide(client, admin, second["proposal"]["id"], "reject")).status_code == 409
    # O histórico vai para a IA nas próximas mensagens (só os textos).
    provider: FakeProvider = app.state.ai_provider
    assert [m.content for m in provider.calls[1].messages] == [
        "Mude o título",
        "Troco o título para Um.",
        "Mude o título",
    ]


async def test_rascunho_nao_salvo(
    app: FastAPI, client: AsyncClient, admin: str, report: dict[str, Any]
) -> None:
    source = report["definition"]["data"]["datasets"][0]["source_id"]
    draft, _ = run(blank(source), ("add_column", {"field": {"column": "full_name"}}))
    app.state.ai_provider = FakeProvider([title("Rascunho")])
    conversation = await open_conversation(client, admin, None)
    assert conversation["report_id"] is None
    proposal = (await ask(client, admin, conversation["id"], draft, None))["answer"]["proposal"]
    assert proposal["base_version"] is None
    applied = (await decide(client, admin, proposal["id"], "apply")).json()
    assert applied["version"] is None
    assert applied["definition"]["layout"]["body"][0]["content"] == [
        {"type": "text", "text": "Rascunho"}
    ]
    undo = await decide(client, admin, proposal["id"], "undo")
    assert undo.status_code == 409
    assert undo.json()["error"]["message"] == "No rascunho, use “Desfazer” do editor."


async def test_passos_linha_a_linha(
    app: FastAPI, client: AsyncClient, admin: str, report: dict[str, Any]
) -> None:
    """Com NDJSON, a tela recebe o que o Copilot está fazendo e, no fim, o resultado."""
    search = AIResult(text="", tool_calls=(ToolCall("r1", "search_catalog", {"query": "nome"}),))
    app.state.ai_provider = FakeProvider([search, title("Equipe")])
    conversation = await open_conversation(client, admin, report["id"])
    path = f"{URL}/conversations/{conversation['id']}/messages"
    body = {"message": "Mude o título", "definition": report["definition"], "base_version": 1}
    ndjson = {**auth_header(admin), "Accept": "application/x-ndjson"}

    response = await client.post(path, json=body, headers=ndjson)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    lines = [json.loads(line) for line in response.text.splitlines()]
    assert [line["text"] for line in lines if line["type"] == "step"] == [
        "Lendo o relatório e as tabelas do banco",
        "Analisando o pedido",
        "Procurando “nome” nas tabelas",
        "Analisando o que encontrou",
        "Conferindo a proposta (1 mudança)",
    ]
    result = lines[-1]
    assert result["type"] == "result"
    assert result["answer"]["proposal"]["summaries"] == ["Título do relatório: “Equipe”"]
    assert result["remaining_today"] == 19

    # Erro no meio do trabalho: vem como a última linha.
    response = await client.post(path, json={**body, "base_version": None}, headers=ndjson)
    last = json.loads(response.text.splitlines()[-1])
    assert (last["type"], last["status"], last["error"]["code"]) == (
        "error",
        422,
        "base_version_required",
    )


async def test_quem_pode_e_o_que_falta(
    app: FastAPI,
    client: AsyncClient,
    make_user: UserFactory,
    admin: str,
    report: dict[str, Any],
) -> None:
    viewer = await login(client, (await make_user(role="viewer")).email)
    other = await login(client, (await make_user(role="admin")).email)
    response = await client.post(
        f"{URL}/conversations", json={"report_id": report["id"]}, headers=auth_header(viewer)
    )
    assert response.status_code == 403

    conversation = await open_conversation(client, admin, report["id"])
    body = {"message": "Oi", "definition": report["definition"], "base_version": 1}
    path = f"{URL}/conversations/{conversation['id']}/messages"
    # Sem IA configurada: indisponível.
    response = await client.post(path, json=body, headers=auth_header(admin))
    assert response.json()["error"]["code"] == "copilot_unavailable"

    app.state.ai_provider = FakeProvider(["Olá!"])
    # A conversa é de quem a abriu.
    assert (await client.post(path, json=body, headers=auth_header(other))).status_code == 404
    # Relatório salvo: a versão aberta é obrigatória.
    response = await client.post(
        path, json={**body, "base_version": None}, headers=auth_header(admin)
    )
    assert response.json()["error"]["code"] == "base_version_required"
    sent = (await client.post(path, json=body, headers=auth_header(admin))).json()
    assert (sent["answer"]["kind"], sent["answer"]["proposal"], sent["definition"]) == (
        "answer",
        None,
        None,
    )


# --- Resposta com um número -----------------------------------------------------------------------


def count_active() -> AIResult:
    return AIResult(
        text="Conto os ativos.",
        tool_calls=(
            ToolCall("c1", "answer_number", {"label": "Ativos", "table": "hr.employees"}),
            ToolCall(
                "c2",
                "add_filter",
                {"field": {"column": "status"}, "operator": "equals", "values": ["ACTIVE"]},
            ),
        ),
    )


async def test_numero_na_conversa(
    app: FastAPI,
    client: AsyncClient,
    session: AsyncSession,
    admin: str,
    make_user: UserFactory,
    report: dict[str, Any],
) -> None:
    """O número volta só para a tela (não é guardado nem vai para a IA); a conversa reaberta
    roda a conta de novo; o relatório não muda."""
    app.state.ai_provider = FakeProvider([count_active(), "De nada!"])
    conversation = await open_conversation(client, admin, report["id"])
    sent = await ask(
        client, admin, conversation["id"], report["definition"], 1, "Quantos ativos temos hoje?"
    )
    answer = sent["answer"]
    assert (answer["kind"], answer["content"], sent["definition"]) == (
        "number",
        "Mostrei o número: Ativos.",
        None,
    )
    number = answer["number"]
    assert number["label"] == "Ativos"
    assert number["summaries"][0] == "Conta: quantidade de registros de Colaboradores"
    value = number["value"]
    assert value.isdigit() and int(value) > 0

    # Conferido com a prévia da própria conta (a lista de quem entrou nela).
    preview = await client.post(
        "/api/v1/reports/preview",
        json={"definition": number["definition"]},
        headers=auth_header(admin),
    )
    table = next(b for b in preview.json()["body"] if b["type"] == "data_table")
    assert table["totals"][0]["cell"]["text"] == value == str(table["total"])

    # Reaberta: a conta está lá, o número não; “mostrar de novo” roda outra vez.
    reopened = await open_conversation(client, admin, report["id"])
    stored = reopened["messages"][-1]
    assert (stored["kind"], stored["number"]["value"]) == ("number", None)
    again = await client.post(f"{URL}/messages/{stored['id']}/number", headers=auth_header(admin))
    assert again.json() == {"value": value}
    logged = await session.scalar(
        select(AuditLog)
        .where(AuditLog.action == "report.previewed")
        .order_by(AuditLog.occurred_at.desc())
        .limit(1)
    )
    assert logged is not None and logged.details["copilot_number"] is True

    # A IA não vê o número no histórico.
    await ask(client, admin, conversation["id"], report["definition"], 1, "Obrigado")
    provider = app.state.ai_provider
    assert all(value not in m.content for m in provider.calls[-1].messages)

    # Só quem fez a pergunta roda a conta de novo.
    other = await login(client, (await make_user(role="admin")).email)
    response = await client.post(
        f"{URL}/messages/{stored['id']}/number", headers=auth_header(other)
    )
    assert response.status_code == 404
