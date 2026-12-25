"""Valores que existem num campo do banco: filtros e opções de pergunta."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.catalog import values as values_module
from app.catalog.models import CatalogColumn
from app.organizations.models import Organization
from tests.conftest import DemoEngine, UserFactory, auth_header, login
from tests.test_catalog import create_source, discover


@pytest.fixture
async def admin(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


async def column_id(client: AsyncClient, token: str, source: str, table: str, column: str) -> str:
    listing = await client.get(f"/api/v1/datasources/{source}/catalog", headers=auth_header(token))
    [found] = [t for t in listing.json()["tables"] if t["name"].lower() == table]
    detail = await client.get(
        f"/api/v1/datasources/{source}/catalog/tables/{found['id']}", headers=auth_header(token)
    )
    [wanted] = [c for c in detail.json()["columns"] if c["name"].lower() == column]
    result: str = wanted["id"]
    return result


async def values(client: AsyncClient, token: str, source: str, column: str) -> Any:
    return await client.get(
        f"/api/v1/datasources/{source}/catalog/columns/{column}/values", headers=auth_header(token)
    )


@pytest.fixture
async def source(client: AsyncClient, admin: str, hr_demo: dict[str, Any]) -> str:
    created = await create_source(client, admin, hr_demo)
    await discover(client, admin, created, ["hr"])
    return created


async def test_distinct_values_in_order(
    client: AsyncClient, session: AsyncSession, admin: str, source: str
) -> None:
    status = await column_id(client, admin, source, "employees", "status")
    response = await values(client, admin, source, status)
    assert response.status_code == 200, response.text
    assert response.json() == {"values": ["ACTIVE", "ON_LEAVE", "TERMINATED"], "truncated": False}

    departments = await column_id(client, admin, source, "departments", "name")
    names = (await values(client, admin, source, departments)).json()["values"]
    assert names == sorted(set(names)) and len(names) == 10  # repetidos saem, em ordem
    assert names[0] == "Atendimento ao Cliente"

    number = await column_id(client, admin, source, "employees", "registration_number")
    first = (await values(client, admin, source, number)).json()["values"][:3]
    assert all(isinstance(v, int) for v in first) and first == sorted(first)

    [event, *_] = list(
        await session.scalars(
            select(AuditLog)
            .where(AuditLog.action == "catalog.values_read")
            .order_by(AuditLog.occurred_at)
        )
    )
    assert event.details == {
        "data_source": "RH postgresql",
        "table": "hr.employees",
        "column": "status",
        "count": 3,
        "truncated": False,
    }  # nunca os valores


async def test_limit(
    client: AsyncClient, admin: str, source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(values_module, "MAX_VALUES", 4)
    departments = await column_id(client, admin, source, "departments", "name")
    body = (await values(client, admin, source, departments)).json()
    assert (len(body["values"]), body["truncated"]) == (4, True)


async def test_only_usable_fields(
    client: AsyncClient, session: AsyncSession, admin: str, source: str
) -> None:
    admission = await column_id(client, admin, source, "employees", "admission_date")
    response = await values(client, admin, source, admission)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "values_not_available")
    assert "texto ou número inteiro" in response.json()["error"]["message"]

    status = await column_id(client, admin, source, "employees", "status")
    await session.execute(
        update(CatalogColumn).where(CatalogColumn.name == "status").values(enabled=False)
    )
    await session.flush()
    hidden = await values(client, admin, source, status)
    assert hidden.status_code == 422
    assert "marcado para não ser usado" in hidden.json()["error"]["message"]


async def test_permissions_and_organizations(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, admin: str, source: str
) -> None:
    status = await column_id(client, admin, source, "employees", "status")
    viewer = await login(client, (await make_user(role="viewer")).email)
    assert (await values(client, viewer, source, status)).status_code == 403
    analyst = await login(client, (await make_user(role="analyst")).email)
    assert (await values(client, analyst, source, status)).status_code == 200

    other = Organization(name="Concorrente", slug="concorrente-valores")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    assert (await values(client, outsider, source, status)).status_code == 404


async def test_same_values_in_every_database(
    client: AsyncClient, admin: str, source: str, demo_engine: DemoEngine
) -> None:
    other = await create_source(client, admin, demo_engine.connection())
    schemas = await client.get(f"/api/v1/datasources/{other}/schemas", headers=auth_header(admin))
    [schema] = [s["name"] for s in schemas.json() if s["tables"] == 4]
    await discover(client, admin, other, [schema])
    for table, column in [("employees", "status"), ("departments", "name")]:
        expected = await values(
            client, admin, source, await column_id(client, admin, source, table, column)
        )
        got = await values(
            client, admin, other, await column_id(client, admin, other, table, column)
        )
        assert got.status_code == 200, got.text
        assert got.json() == expected.json(), (demo_engine.kind, table)
