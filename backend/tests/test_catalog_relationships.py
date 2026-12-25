"""Ligações entre tabelas: do banco, manuais e o que acontece na redescoberta."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.catalog.models import CatalogColumn
from app.connectors import discovery as discovery_module
from app.organizations.models import Organization
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import by_name, catalog, create_source, discover


@pytest.fixture
async def admin_token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def hr(client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]) -> dict[str, Any]:
    """Fonte de RH descoberta, com os ids das tabelas."""
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])
    tables = by_name((await catalog(client, admin_token, source_id))["tables"])
    return {"source": source_id, **{name: table["id"] for name, table in tables.items()}}


async def detail(client: AsyncClient, token: str, hr: dict[str, Any], name: str) -> dict[str, Any]:
    response = await client.get(
        f"/api/v1/datasources/{hr['source']}/catalog/tables/{hr[name]}", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def names(links: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {link["name"]: link for link in links}


async def create(
    client: AsyncClient,
    token: str,
    hr: dict[str, Any],
    source: str,
    target: str,
    pairs: list[tuple[str, str]],
    name: str | None = None,
) -> Response:
    body: dict[str, Any] = {
        "from_table_id": hr[source],
        "to_table_id": hr[target],
        "pairs": [{"from_column": a, "to_column": b} for a, b in pairs],
    }
    if name is not None:
        body["name"] = name
    return await client.post(
        f"/api/v1/datasources/{hr['source']}/catalog/relationships",
        json=body,
        headers=auth_header(token),
    )


async def patch(
    client: AsyncClient, token: str, hr: dict[str, Any], link_id: str, body: dict[str, Any]
) -> Response:
    return await client.patch(
        f"/api/v1/datasources/{hr['source']}/catalog/relationships/{link_id}",
        json=body,
        headers=auth_header(token),
    )


async def test_database_links_come_in_with_friendly_names(
    client: AsyncClient, admin_token: str, hr: dict[str, Any]
) -> None:
    employees = await detail(client, admin_token, hr, "employees")
    links = names(employees["references"])
    # Um campo só com nome amigável ("Gestor imediato"); senão, o nome da tabela de destino.
    assert set(links) == {"Cargos", "Departamentos", "Empresas do grupo", "Gestor imediato"}
    manager = links["Gestor imediato"]
    assert (manager["origin"], manager["enabled"], manager["custom_name"]) == (
        "declared",
        True,
        None,
    )
    assert (manager["from_table"], manager["to_table"]) == ("Colaboradores", "Colaboradores")
    assert manager["pairs"] == [
        {
            "from_column": {"name": "manager_id", "label": "Gestor imediato"},
            "to_column": {"name": "id", "label": None},
        }
    ]
    assert not any(link["broken"] or link["type_mismatch"] for link in links.values())

    departments = await detail(client, admin_token, hr, "departments")
    assert [link["from_table"] for link in departments["referenced_by"]] == ["Colaboradores"]


async def test_manual_link_by_two_fields(
    client: AsyncClient, session: AsyncSession, admin_token: str, hr: dict[str, Any]
) -> None:
    response = await create(
        client,
        admin_token,
        hr,
        "employees",
        "departments",
        [("company_id", "company_id"), ("department_id", "id")],
        name="  Departamento   na empresa ",
    )
    assert response.status_code == 201, response.text
    link = response.json()
    assert (link["origin"], link["name"], link["custom_name"]) == (
        "manual",
        "Departamento na empresa",
        "Departamento na empresa",
    )
    assert [(p["from_column"]["name"], p["to_column"]["name"]) for p in link["pairs"]] == [
        ("company_id", "company_id"),
        ("department_id", "id"),
    ]

    employees = await detail(client, admin_token, hr, "employees")
    assert "Departamento na empresa" in names(employees["references"])
    departments = await detail(client, admin_token, hr, "departments")
    assert len(departments["referenced_by"]) == 2

    event = await session.scalar(
        select(AuditLog).where(AuditLog.action == "catalog.relationship_created")
    )
    assert event is not None
    assert event.details["pairs"] == ["company_id = company_id", "department_id = id"]


async def test_automatic_names_that_repeat_get_the_fields(
    client: AsyncClient, admin_token: str, hr: dict[str, Any]
) -> None:
    response = await create(
        client, admin_token, hr, "employees", "departments", [("company_id", "company_id")]
    )
    assert response.json()["name"] == "Departamentos (company_id)"
    links = names((await detail(client, admin_token, hr, "employees"))["references"])
    assert {"Departamentos (department_id)", "Departamentos (company_id)"} <= set(links)


async def test_invalid_links(client: AsyncClient, admin_token: str, hr: dict[str, Any]) -> None:
    # A mesma que o banco já declara.
    same = await create(
        client, admin_token, hr, "employees", "departments", [("department_id", "id")]
    )
    assert same.status_code == 409
    assert same.json()["error"]["code"] == "duplicate_relationship"

    missing = await create(client, admin_token, hr, "employees", "departments", [("nope", "id")])
    assert missing.status_code == 422
    assert missing.json()["error"]["message"] == "O campo nope não existe em Colaboradores."

    repeated = await create(
        client,
        admin_token,
        hr,
        "employees",
        "departments",
        [("department_id", "id"), ("department_id", "company_id")],
    )
    assert repeated.json()["error"]["code"] == "invalid_relationship"

    clash = await create(
        client, admin_token, hr, "employees", "positions", [("company_id", "id")], name="cargos"
    )
    assert clash.status_code == 422
    assert clash.json()["error"]["message"] == (
        "Esta tabela já tem uma ligação chamada “cargos”. Dê outro nome."
    )

    empty = await client.post(
        f"/api/v1/datasources/{hr['source']}/catalog/relationships",
        json={"from_table_id": hr["employees"], "to_table_id": hr["departments"], "pairs": []},
        headers=auth_header(admin_token),
    )
    assert empty.status_code == 422


async def test_different_types_are_allowed_but_flagged(
    client: AsyncClient, admin_token: str, hr: dict[str, Any]
) -> None:
    response = await create(
        client, admin_token, hr, "employees", "departments", [("full_name", "id")], name="Teste"
    )
    assert response.status_code == 201
    assert response.json()["type_mismatch"] is True


async def test_rename_disable_and_delete(
    client: AsyncClient, admin_token: str, hr: dict[str, Any]
) -> None:
    declared = names((await detail(client, admin_token, hr, "employees"))["references"])
    departments_link = declared["Departamentos"]["id"]

    renamed = await patch(
        client, admin_token, hr, departments_link, {"name": "Lotação", "enabled": False}
    )
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["enabled"]) == ("Lotação", False)
    # Nome em branco volta ao automático.
    back = await patch(client, admin_token, hr, departments_link, {"name": "  "})
    assert (back.json()["name"], back.json()["custom_name"]) == ("Departamentos", None)
    clash = await patch(client, admin_token, hr, departments_link, {"name": "gestor IMEDIATO"})
    assert clash.json()["error"]["code"] == "duplicate_label"

    url = f"/api/v1/datasources/{hr['source']}/catalog/relationships"
    refused = await client.delete(f"{url}/{departments_link}", headers=auth_header(admin_token))
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "declared_relationship"

    manual = await create(client, admin_token, hr, "employees", "positions", [("company_id", "id")])
    manual_id = manual.json()["id"]
    deleted = await client.delete(f"{url}/{manual_id}", headers=auth_header(admin_token))
    assert deleted.status_code == 204
    links = (await detail(client, admin_token, hr, "employees"))["references"]
    assert manual_id not in {link["id"] for link in links}
    assert (await patch(client, admin_token, hr, manual_id, {"enabled": True})).status_code == 404


async def test_rediscovery_keeps_adjustments_and_marks_vanished_database_links(
    client: AsyncClient,
    session: AsyncSession,
    admin_token: str,
    hr: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    declared = names((await detail(client, admin_token, hr, "employees"))["references"])
    await patch(client, admin_token, hr, declared["Cargos"]["id"], {"enabled": False})
    manual = await create(
        client,
        admin_token,
        hr,
        "employees",
        "companies",
        [("position_id", "id")],
        name="Empregador",
    )
    assert manual.status_code == 201

    # O banco deixa de declarar as FKs: as ligações do banco ficam marcadas, as manuais seguem.
    real = discovery_module.discover
    monkeypatch.setattr(
        discovery_module,
        "discover",
        lambda *args, **kwargs: [replace(t, foreign_keys=()) for t in real(*args, **kwargs)],
    )
    await discover(client, admin_token, hr["source"], ["hr"])
    links = names((await detail(client, admin_token, hr, "employees"))["references"])
    assert all(links[name]["removed"] for name in declared)
    assert links["Empregador"]["removed"] is False

    # As FKs voltam: as ligações também, com o que a pessoa tinha ajustado.
    monkeypatch.setattr(discovery_module, "discover", real)
    await discover(client, admin_token, hr["source"], ["hr"])
    links = names((await detail(client, admin_token, hr, "employees"))["references"])
    assert not any(link["removed"] for link in links.values())
    assert links["Cargos"]["enabled"] is False
    assert links["Cargos"]["id"] == declared["Cargos"]["id"]

    # Um campo da ligação manual some do banco: ela aparece como quebrada.
    await session.execute(
        update(CatalogColumn)
        .where(CatalogColumn.table_id == hr["companies"], CatalogColumn.name == "id")
        .values(removed_at=datetime.now(UTC))
    )
    await session.flush()
    links = names((await detail(client, admin_token, hr, "employees"))["references"])
    assert links["Empregador"]["broken"] is True


async def test_only_managers_change_links_and_only_in_their_organization(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin_token: str,
    hr: dict[str, Any],
) -> None:
    link_id = (await detail(client, admin_token, hr, "employees"))["references"][0]["id"]
    analyst = await login(client, (await make_user(role="analyst")).email)
    assert (await detail(client, analyst, hr, "employees"))["references"]
    create_response = await create(
        client, analyst, hr, "employees", "companies", [("company_id", "id")]
    )
    assert create_response.status_code == 403
    assert (await patch(client, analyst, hr, link_id, {"enabled": False})).status_code == 403

    other = Organization(name="Concorrente", slug="concorrente-ligacoes")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    assert (await patch(client, outsider, hr, link_id, {"enabled": False})).status_code == 404
    response = await create(client, outsider, hr, "employees", "companies", [("company_id", "id")])
    assert response.status_code == 404
