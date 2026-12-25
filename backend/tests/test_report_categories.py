"""Categorias de relatórios: lista sugerida, organizar as categorias e mover relatórios."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.organizations.models import Organization
from app.organizations.service import create_organization
from app.reports.categories import DEFAULT_CATEGORIES, DEFAULT_SUBCATEGORIES
from app.reports.models import ReportCategory
from tests.conftest import UserFactory, auth_header, login
from tests.test_report_definition import example

URL = "/api/v1/report-categories"
REPORTS = "/api/v1/reports"


@pytest.fixture
async def admin(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


async def overview(client: AsyncClient, token: str) -> dict[str, Any]:
    response = await client.get(URL, headers=auth_header(token))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def names(result: dict[str, Any]) -> list[str]:
    return [c["name"] for c in result["categories"]]


async def test_new_organizations_start_with_the_hr_list(session: AsyncSession) -> None:
    organization = await create_organization(session, "Empresa Nova")
    rows = (
        await session.execute(
            select(ReportCategory.id, ReportCategory.name, ReportCategory.parent_id)
            .where(ReportCategory.organization_id == organization.id)
            .order_by(ReportCategory.position)
        )
    ).all()
    assert [name for _, name, parent in rows if parent is None] == DEFAULT_CATEGORIES
    ids = {name: id_ for id_, name, parent in rows if parent is None}
    for parent_name, children in DEFAULT_SUBCATEGORIES.items():
        assert [name for _, name, parent in rows if parent == ids[parent_name]] == children
    assert "Rescisão" not in ids  # dentro de “Colaborador”


async def test_manage_categories(client: AsyncClient, admin: str, make_user: UserFactory) -> None:
    assert await overview(client, admin) == {"categories": []}
    for name in ("Rescisão", "Férias", "Cadastros"):
        response = await client.post(URL, json={"name": f"  {name} "}, headers=auth_header(admin))
        assert response.status_code == 200, response.text
    result = await overview(client, admin)
    assert names(result) == ["Rescisão", "Férias", "Cadastros"]  # na ordem em que entraram

    # Nome repetido (sem acentos nem maiúsculas) e nome vazio.
    repeated = await client.post(URL, json={"name": "FERIAS"}, headers=auth_header(admin))
    assert repeated.status_code == 409
    assert repeated.json()["error"]["message"] == "Já existe a categoria “FERIAS”."
    assert (
        await client.post(URL, json={"name": "  "}, headers=auth_header(admin))
    ).status_code == 422

    ids = {c["name"]: c["id"] for c in result["categories"]}
    renamed = await client.patch(
        f"{URL}/{ids['Rescisão']}", json={"name": "Rescisões"}, headers=auth_header(admin)
    )
    assert names(renamed.json()) == ["Rescisões", "Férias", "Cadastros"]
    order = [ids["Cadastros"], ids["Rescisão"], ids["Férias"]]
    reordered = await client.put(f"{URL}/order", json={"ids": order}, headers=auth_header(admin))
    assert names(reordered.json()) == ["Cadastros", "Rescisões", "Férias"]
    partial = await client.put(f"{URL}/order", json={"ids": order[:2]}, headers=auth_header(admin))
    assert partial.status_code == 422

    # Quem só roda vê o menu; quem edita relatórios move, mas não cuida das categorias.
    viewer = await login(client, (await make_user(role="viewer")).email)
    analyst = await login(client, (await make_user(role="analyst")).email)
    assert names(await overview(client, viewer)) == ["Cadastros", "Rescisões", "Férias"]
    for token in (viewer, analyst):
        assert (
            await client.post(URL, json={"name": "X"}, headers=auth_header(token))
        ).status_code == 403
        assert (
            await client.delete(f"{URL}/{ids['Férias']}", headers=auth_header(token))
        ).status_code == 403


async def test_reports_by_category(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin: str,
    hr_demo: dict[str, Any],
) -> None:
    from tests.test_catalog import create_source, discover

    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    for name in ("Rescisão", "Férias"):
        await client.post(URL, json={"name": name}, headers=auth_header(admin))
    ids = {c["name"]: c["id"] for c in (await overview(client, admin))["categories"]}

    # Criado numa pasta; sem pasta, não (todo relatório fica numa).
    placed = await client.post(
        REPORTS,
        json={
            "name": "Termos de rescisão",
            "category_id": ids["Rescisão"],
            "definition": example(source),
        },
        headers=auth_header(admin),
    )
    assert placed.status_code == 201, placed.text
    assert placed.json()["category"] == {"id": ids["Rescisão"], "name": "Rescisão", "parent": None}
    loose = await client.post(
        REPORTS,
        json={"name": "Sem pasta", "definition": example(source)},
        headers=auth_header(admin),
    )
    assert loose.status_code == 422

    def listed(query: str) -> Any:
        return client.get(f"{REPORTS}{query}", headers=auth_header(admin))

    assert [r["name"] for r in (await listed(f"?category={ids['Rescisão']}")).json()] == [
        "Termos de rescisão"
    ]
    assert len((await listed("")).json()) == 1
    counts = await overview(client, admin)
    assert [c["report_count"] for c in counts["categories"]] == [1, 0]

    # Mover não cria versão; renomear sem mandar a categoria não mexe nela.
    report_id = placed.json()["id"]
    moved = await client.patch(
        f"{REPORTS}/{report_id}", json={"category_id": ids["Férias"]}, headers=auth_header(admin)
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["category"]["name"], moved.json()["current_version"]) == ("Férias", 1)
    renamed = await client.patch(
        f"{REPORTS}/{report_id}", json={"name": "Termos"}, headers=auth_header(admin)
    )
    assert renamed.json()["category"]["name"] == "Férias"
    event = await session.scalar(select(AuditLog).where(AuditLog.action == "report.moved"))
    assert event is not None
    assert (event.details["before"], event.details["after"]) == ("Rescisão", "Férias")

    # Categoria de outra organização não serve.
    other = Organization(name="Outra", slug="outra-categorias")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    await client.post(URL, json={"name": "Deles"}, headers=auth_header(outsider))
    theirs = (await overview(client, outsider))["categories"][0]["id"]
    stolen = await client.patch(
        f"{REPORTS}/{report_id}", json={"category_id": theirs}, headers=auth_header(admin)
    )
    assert stolen.status_code == 404
    nowhere = await client.patch(
        f"{REPORTS}/{report_id}", json={"category_id": None}, headers=auth_header(admin)
    )
    assert nowhere.status_code == 422
    assert (
        await client.delete(f"{URL}/{ids['Férias']}", headers=auth_header(outsider))
    ).status_code == 404

    # Pasta com relatório não se remove: nada é apagado sem querer.
    inside = await client.get(f"{URL}/{ids['Férias']}/removal", headers=auth_header(admin))
    assert inside.json() == {"reports": 1, "archived": 0}
    refused = await client.delete(f"{URL}/{ids['Férias']}", headers=auth_header(admin))
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == (
        "“Férias” tem 1 relatório. Mova para outra pasta antes de remover."
    )
    # Mudou de pasta; aí a vazia sai.
    await client.patch(
        f"{REPORTS}/{report_id}", json={"category_id": ids["Rescisão"]}, headers=auth_header(admin)
    )
    removed = await client.delete(f"{URL}/{ids['Férias']}", headers=auth_header(admin))
    assert names(removed.json()) == ["Rescisão"]


async def test_subcategories(client: AsyncClient, admin: str) -> None:
    for name in ("Colaborador", "Férias"):
        await client.post(URL, json={"name": name}, headers=auth_header(admin))
    top = {c["name"]: c["id"] for c in (await overview(client, admin))["categories"]}
    parent = top["Colaborador"]
    for name in ("Documentos", "Históricos", "Férias"):  # “Férias” também existe em cima
        response = await client.post(
            URL, json={"name": name, "parent_id": parent}, headers=auth_header(admin)
        )
        assert response.status_code == 200, response.text
    result = await overview(client, admin)
    assert names(result) == ["Colaborador", "Férias"]
    subs = result["categories"][0]["subcategories"]
    assert [s["name"] for s in subs] == ["Documentos", "Históricos", "Férias"]
    sub = {s["name"]: s["id"] for s in subs}

    # Repetida entre irmãs; e não há subcategoria de subcategoria.
    repeated = await client.post(
        URL, json={"name": "documentos", "parent_id": parent}, headers=auth_header(admin)
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["message"] == (
        "Já existe a subcategoria “documentos” em “Colaborador”."
    )
    deeper = await client.post(
        URL, json={"name": "X", "parent_id": sub["Documentos"]}, headers=auth_header(admin)
    )
    assert deeper.status_code == 422

    # Reordenar as subcategorias de uma categoria (todas as irmãs).
    order = [sub["Férias"], sub["Documentos"], sub["Históricos"]]
    reordered = await client.put(
        f"{URL}/order", json={"ids": order, "parent_id": parent}, headers=auth_header(admin)
    )
    assert [s["name"] for s in reordered.json()["categories"][0]["subcategories"]] == [
        "Férias",
        "Documentos",
        "Históricos",
    ]
    mixed = await client.put(
        f"{URL}/order", json={"ids": [parent, *order]}, headers=auth_header(admin)
    )
    assert mixed.status_code == 422


async def test_reports_in_subcategories(
    client: AsyncClient,
    session: AsyncSession,
    admin: str,
    hr_demo: dict[str, Any],
) -> None:
    from tests.test_catalog import create_source, discover

    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    parent = (
        await client.post(URL, json={"name": "Colaborador"}, headers=auth_header(admin))
    ).json()["categories"][0]["id"]

    async def make(name: str, category: str) -> Any:
        return await client.post(
            REPORTS,
            json={"name": name, "category_id": category, "definition": example(source)},
            headers=auth_header(admin),
        )

    # Antes de ter subcategorias, a categoria recebe relatório direto.
    direct = (await make("Ficha", parent)).json()["id"]
    for name in ("Documentos", "Históricos"):
        await client.post(URL, json={"name": name, "parent_id": parent}, headers=auth_header(admin))
    subs = (await overview(client, admin))["categories"][0]["subcategories"]
    documents, history = subs[0]["id"], subs[1]["id"]

    # Com subcategorias, não mais: só nelas (o que já estava direto continua lá).
    refused = await make("Outra ficha", parent)
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == (
        "“Colaborador” tem subcategorias: escolha uma delas para o relatório."
    )
    in_docs = (await make("Contratos", documents)).json()["id"]
    await make("Histórico salarial", history)
    opened = (await client.get(f"{REPORTS}/{in_docs}", headers=auth_header(admin))).json()
    assert opened["category"] == {
        "id": documents,
        "name": "Documentos",
        "parent": {"id": parent, "name": "Colaborador"},
    }
    back = await client.patch(
        f"{REPORTS}/{in_docs}", json={"category_id": parent}, headers=auth_header(admin)
    )
    assert back.status_code == 422

    # A categoria lista também os das subcategorias; a subcategoria, só os dela.
    listed = await client.get(f"{REPORTS}?category={parent}", headers=auth_header(admin))
    assert sorted(r["name"] for r in listed.json()) == ["Contratos", "Ficha", "Histórico salarial"]
    only = await client.get(f"{REPORTS}?category={documents}", headers=auth_header(admin))
    assert [r["name"] for r in only.json()] == ["Contratos"]
    counts = (await overview(client, admin))["categories"][0]
    assert counts["report_count"] == 1
    assert [s["report_count"] for s in counts["subcategories"]] == [1, 1]

    # Mover o que estava direto para a subcategoria fica na auditoria com o caminho.
    await client.patch(
        f"{REPORTS}/{direct}", json={"category_id": history}, headers=auth_header(admin)
    )
    event = await session.scalar(select(AuditLog).where(AuditLog.action == "report.moved"))
    assert event is not None
    assert (event.details["before"], event.details["after"]) == (
        "Colaborador",
        "Colaborador › Históricos",
    )

    # Só se remove pasta vazia: a categoria conta os das subcategorias.
    inside = await client.get(f"{URL}/{parent}/removal", headers=auth_header(admin))
    assert inside.json() == {"reports": 3, "archived": 0}
    assert (await client.delete(f"{URL}/{parent}", headers=auth_header(admin))).status_code == 409
    await client.patch(
        f"{REPORTS}/{in_docs}", json={"category_id": history}, headers=auth_header(admin)
    )
    removed = await client.delete(f"{URL}/{documents}", headers=auth_header(admin))
    assert [s["name"] for s in removed.json()["categories"][0]["subcategories"]] == ["Históricos"]
    left = await session.scalar(select(ReportCategory).where(ReportCategory.id == documents))
    assert left is None
