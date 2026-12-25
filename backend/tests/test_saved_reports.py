"""Relatórios salvos: versões imutáveis, conflito, comparar, restaurar, arquivar."""

import copy
import uuid
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.organizations.models import Organization
from app.reports.models import ReportVersion
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example

URL = "/api/v1/reports"
NAME = "Colaboradores ativos por departamento"


@pytest.fixture
async def admin(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin", full_name="Ana Admin")).email)


@pytest.fixture
async def source_id(client: AsyncClient, admin: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    return source


CATEGORIES = "/api/v1/report-categories"
FOLDER = "Testes"


async def folder(client: AsyncClient, token: str) -> str:
    """Uma pasta para os relatórios dos testes (todo relatório fica numa pasta)."""
    listing = (await client.get(CATEGORIES, headers=auth_header(token))).json()["categories"]
    found = next((c["id"] for c in listing if c["name"] == FOLDER), None)
    if found is None:
        created = await client.post(CATEGORIES, json={"name": FOLDER}, headers=auth_header(token))
        if created.status_code != 200:  # quem não organiza pastas (o pedido vai ser recusado)
            return str(uuid.uuid4())
        found = next(c["id"] for c in created.json()["categories"] if c["name"] == FOLDER)
    folder_id: str = found
    return folder_id


async def create(
    client: AsyncClient, token: str, definition: dict[str, Any], name: str = NAME
) -> Response:
    return await client.post(
        URL,
        json={
            "name": name,
            "description": "Para o RH",
            "category_id": await folder(client, token),
            "definition": definition,
        },
        headers=auth_header(token),
    )


async def save(
    client: AsyncClient,
    token: str,
    report_id: str,
    definition: dict[str, Any],
    base: int,
    note: str | None = None,
) -> Response:
    return await client.post(
        f"{URL}/{report_id}/versions",
        json={"definition": definition, "base_version": base, "note": note},
        headers=auth_header(token),
    )


def changed(definition: dict[str, Any]) -> dict[str, Any]:
    """v2: inclui a empresa, troca o filtro de situação, o título e a orientação."""
    document = copy.deepcopy(definition)
    dataset = document["data"]["datasets"][0]
    dataset["joins"].append(
        {"key": "empresa", "via": ["company_id"], "table": {"schema": "hr", "table": "companies"}}
    )
    dataset["fields"].append(
        {"key": "empresa", "ref": {"table": "empresa", "column": "trade_name"}, "label": "Empresa"}
    )
    dataset["filter"]["items"][0] = {
        "type": "condition",
        "field": {"table": "root", "column": "status"},
        "operator": "in_list",
        "value": ["ACTIVE", "ON_LEAVE"],
    }
    document["layout"]["header"][0]["content"][0]["text"] = "Quadro de pessoal"
    document["layout"]["body"][1]["columns"].append({"key": "empresa"})
    document["page"] = {"orientation": "landscape"}
    return document


async def test_full_cycle(
    client: AsyncClient, session: AsyncSession, admin: str, source_id: str
) -> None:
    v1 = example(source_id)
    created = await create(client, admin, v1)
    assert created.status_code == 201, created.text
    report = created.json()
    report_id = report["id"]
    assert (report["name"], report["current_version"], report["needs_attention"]) == (
        NAME,
        1,
        False,
    )
    assert report["version"]["created_by"]["name"] == "Ana Admin"
    assert report["errors"] == []
    assert report["data_sources"] == [{"id": source_id, "name": "RH postgresql"}]

    saved = await save(client, admin, report_id, changed(v1), base=1, note="incluí a empresa")
    assert saved.status_code == 201, saved.text
    assert (saved.json()["current_version"], saved.json()["saved"]) == (2, True)

    # Salvar sem mudança não cria versão.
    again = await save(client, admin, report_id, changed(v1), base=2)
    assert (again.json()["current_version"], again.json()["saved"]) == (2, False)

    versions = (await client.get(f"{URL}/{report_id}/versions", headers=auth_header(admin))).json()
    assert [(v["number"], v["source"], v["note"]) for v in versions] == [
        (2, "user", "incluí a empresa"),
        (1, "user", None),
    ]

    compared = await client.get(
        f"{URL}/{report_id}/compare", params={"from": 1, "to": 2}, headers=auth_header(admin)
    )
    summary = [(c["area"], c["message"]) for c in compared.json()["summary"]]
    assert summary == [
        ("page", "Página em paisagem"),
        ("data", "Conjunto “colaboradores” — Junção incluída: empresa (companies)"),
        ("data", "Conjunto “colaboradores” — Campo incluído: Empresa (empresa.trade_name)"),
        (
            "data",
            "Conjunto “colaboradores” — filtro incluído: root.status está na lista ACTIVE, "
            "ON_LEAVE",
        ),
        ("data", "Conjunto “colaboradores” — filtro retirado: root.status é igual a ACTIVE"),
        ("layout", "No cabeçalho: Título “Quadro de pessoal” alterado"),
        ("layout", "No corpo: Tabela de “colaboradores” alterada (colunas incluídas: empresa)"),
    ]
    paths = {c["path"] for c in compared.json()["technical"]}
    assert "page.orientation" in paths
    assert "layout.header[0].content[0].text" in paths

    restored = await client.post(
        f"{URL}/{report_id}/restore",
        json={"version": 1, "base_version": 2, "note": "voltei"},
        headers=auth_header(admin),
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert (
        body["current_version"],
        body["version"]["source"],
        body["version"]["restored_from"],
    ) == (
        3,
        "restore",
        1,
    )
    first = (
        await client.get(f"{URL}/{report_id}", params={"version": 1}, headers=auth_header(admin))
    ).json()
    assert body["definition"] == first["definition"]

    # O relatório salvo roda com dados reais.
    opened = (await client.get(f"{URL}/{report_id}", headers=auth_header(admin))).json()
    preview = await client.post(
        f"{URL}/preview", json={"definition": opened["definition"]}, headers=auth_header(admin)
    )
    assert preview.json()["body"][1]["totals"][0]["cell"]["text"] == "501"

    actions = list(
        await session.scalars(
            select(AuditLog.action)
            .where(AuditLog.resource_id == report_id)
            .order_by(AuditLog.occurred_at)
        )
    )
    assert actions == ["report.created", "report.version_saved", "report.restored"]


async def test_two_people_editing(
    client: AsyncClient, make_user: UserFactory, admin: str, source_id: str
) -> None:
    report = (await create(client, admin, example(source_id))).json()
    bruno = await login(client, (await make_user(role="analyst", full_name="Bruno Souza")).email)

    # Os dois abriram a versão 1; Bruno salva primeiro.
    assert (
        await save(client, bruno, report["id"], changed(example(source_id)), base=1)
    ).status_code == 201
    mine = example(source_id)
    mine["data"]["datasets"][0]["limit"] = 100
    conflict = await save(client, admin, report["id"], mine, base=1)
    assert conflict.status_code == 409
    error = conflict.json()["error"]
    assert error["code"] == "version_conflict"
    assert error["message"].startswith("Bruno Souza salvou a versão 2 em ")
    assert error["message"].endswith(
        "depois da versão 1 que você abriu. Abra a versão atual ou salve como cópia."
    )
    assert error["details"]["current_version"] == 2

    # Salvar como cópia não perde o trabalho.
    copy_of = await client.post(
        f"{URL}/{report['id']}/duplicate", json={"name": "Minha versão"}, headers=auth_header(admin)
    )
    assert copy_of.status_code == 201
    assert (copy_of.json()["current_version"], copy_of.json()["version"]["source"]) == (
        1,
        "duplicate",
    )
    assert copy_of.json()["version"]["note"] == f"Cópia de “{NAME}” (versão 2)"


async def test_saving_with_catalog_problems_and_malformed(
    client: AsyncClient, admin: str, source_id: str
) -> None:
    document = example(source_id)
    document["data"]["datasets"][0]["fields"][0]["ref"]["column"] = "apelido"
    created = await create(client, admin, document)
    assert created.status_code == 201
    assert created.json()["needs_attention"] is True
    assert created.json()["errors"][0]["message"] == "O campo apelido não existe em Colaboradores."
    listed = (await client.get(URL, headers=auth_header(admin))).json()
    assert [r["needs_attention"] for r in listed] == [True]

    malformed = example(source_id)
    del malformed["layout"]
    response = await save(client, admin, created.json()["id"], malformed, base=1)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_definition"
    assert response.json()["error"]["details"] == [
        {"path": "layout", "message": "Campo obrigatório."}
    ]


async def test_names_and_rename(
    client: AsyncClient, make_user: UserFactory, admin: str, source_id: str
) -> None:
    report = (await create(client, admin, example(source_id))).json()
    same = await create(
        client, admin, example(source_id), name="colaboradores ATIVOS por  departamento"
    )
    assert same.status_code == 409
    assert same.json()["error"]["message"] == (
        "Já existe um relatório chamado “colaboradores ATIVOS por departamento”."
    )
    other = (await create(client, admin, example(source_id), name="Outro")).json()
    taken = await client.patch(
        f"{URL}/{other['id']}", json={"name": NAME}, headers=auth_header(admin)
    )
    assert taken.status_code == 409
    renamed = await client.patch(
        f"{URL}/{other['id']}",
        json={"name": "Folha mensal", "description": None},
        headers=auth_header(admin),
    )
    assert (renamed.json()["name"], renamed.json()["description"]) == ("Folha mensal", None)

    # Arquivar saiu: não há rota para isso nem lista de arquivados.
    gone = await client.delete(f"{URL}/{report['id']}", headers=auth_header(admin))
    assert gone.status_code == 405
    assert len((await client.get(URL, headers=auth_header(admin))).json()) == 2


async def test_roles_and_organizations(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, admin: str, source_id: str
) -> None:
    report = (await create(client, admin, example(source_id))).json()
    viewer = await login(client, (await make_user(role="viewer")).email)
    assert (await client.get(URL, headers=auth_header(viewer))).status_code == 200
    assert (
        await client.get(f"{URL}/{report['id']}", headers=auth_header(viewer))
    ).status_code == 200
    assert (await create(client, viewer, example(source_id), name="X")).status_code == 403
    assert (await save(client, viewer, report["id"], example(source_id), base=1)).status_code == 403

    other = Organization(name="Concorrente", slug="concorrente-relatorios-salvos")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    assert (await client.get(URL, headers=auth_header(outsider))).json() == []
    for response in (
        await client.get(f"{URL}/{report['id']}", headers=auth_header(outsider)),
        await save(client, outsider, report["id"], example(source_id), base=1),
        await client.get(f"{URL}/{report['id']}/versions", headers=auth_header(outsider)),
    ):
        assert response.status_code == 404


async def test_versions_cannot_be_changed(
    client: AsyncClient, session: AsyncSession, admin: str, source_id: str
) -> None:
    await create(client, admin, example(source_id))
    for statement in (
        update(ReportVersion).values(note="alterada"),
        delete(ReportVersion),
    ):
        with pytest.raises(DBAPIError, match="imutáveis"):
            async with session.begin_nested():
                await session.execute(statement)


def test_compare_messages() -> None:
    import uuid

    from app.reports.definition import ReportDefinition
    from app.reports.diff import summarize

    def normalized(document: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = ReportDefinition.model_validate(document).model_dump(
            mode="json", by_alias=True
        )
        return result

    before = example(str(uuid.uuid4()))
    after = copy.deepcopy(before)
    after["data"]["parameters"].append({"key": "ate", "label": "Até", "type": "date"})
    dataset = after["data"]["datasets"][0]
    dataset["filter"]["op"] = "or"
    dataset["group_by"] = []
    dataset["limit"] = 100
    after["layout"]["body"].insert(0, {"type": "page_break"})
    after["layout"]["footer"] = []
    messages = [c.message for c in summarize(normalized(before), normalized(after))]
    assert messages == [
        "Pergunta incluída: Até (ate)",
        "Conjunto “colaboradores” — a combinação dos filtros (e/ou) mudou",
        "Conjunto “colaboradores” — agrupamento: era departamento, agora nenhum",
        "Conjunto “colaboradores” — limite de linhas: era 50000, agora 100",
        "No corpo: Quebra de página incluída",
        "No rodapé: Número da página retirado",
    ]

    texted = copy.deepcopy(before)
    texted["layout"]["body"].append(
        {
            "type": "paragraph",
            "content": [{"type": "text", "text": "Em "}, {"type": "current_date"}],
        }
    )
    messages = [c.message for c in summarize(normalized(before), normalized(texted))]
    assert messages == ["No corpo: Texto “Em [data de emissão]” incluído"]

    # Texto novo antes da tabela, e a tabela também mudou: não é “tabela trocada por texto”.
    moved = copy.deepcopy(before)
    moved["layout"]["body"].insert(
        1, {"type": "paragraph", "content": [{"type": "text", "text": "Oi"}]}
    )
    moved["layout"]["body"][2]["style"] = {"compact": True}
    messages = [c.message for c in summarize(normalized(before), normalized(moved))]
    assert messages == [
        "No corpo: Tabela de “colaboradores” alterada (aparência mudou)",
        "No corpo: Texto “Oi” incluído",
    ]

    styled = copy.deepcopy(before)
    table = styled["layout"]["body"][1]
    table["columns"][0]["width_pct"] = 20
    table["style"] = {"striped": True}
    messages = [c.message for c in summarize(normalized(before), normalized(styled))]
    assert messages == [
        "No corpo: Tabela de “colaboradores” alterada (títulos, larguras, alinhamento ou formato "
        "das colunas mudaram; aparência mudou)"
    ]
