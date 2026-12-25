"""Descoberta da estrutura: API, catálogo, diferenças e os cinco bancos."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.catalog import service as catalog_service
from app.catalog.models import CatalogColumn, CatalogTable
from app.connectors import discovery as discovery_module
from app.connectors.discovery import logical_type
from app.organizations.models import Organization
from tests.conftest import DemoEngine, UserFactory, auth_header, login

# Colunas do banco fictício de RH e o tipo simples esperado — igual em todos os bancos.
EXPECTED_TYPES = {
    "companies": {"id": "integer", "cnpj": "text", "state": "text"},
    "positions": {"base_salary": "decimal", "title": "text"},
    "employees": {
        "id": "integer",
        "full_name": "text",
        "birth_date": "date",
        "salary": "decimal",
        "manager_id": "integer",
        "termination_date": "date",
    },
}
EXPECTED_LINKS = {
    ("departments", "companies"),
    ("employees", "companies"),
    ("employees", "departments"),
    ("employees", "employees"),  # gestor
    ("employees", "positions"),
}


@pytest.fixture
async def admin_token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


async def create_source(client: AsyncClient, token: str, connection: dict[str, Any]) -> str:
    body = {"name": f"RH {connection['kind']}", **connection}
    response = await client.post("/api/v1/datasources", json=body, headers=auth_header(token))
    assert response.status_code == 201, response.text
    source_id: str = response.json()["id"]
    return source_id


async def discover(
    client: AsyncClient, token: str, source_id: str, schemas: list[str], views: bool = False
) -> dict[str, Any]:
    response = await client.post(
        f"/api/v1/datasources/{source_id}/discover",
        json={"schemas": schemas, "include_views": views},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def catalog(client: AsyncClient, token: str, source_id: str) -> dict[str, Any]:
    response = await client.get(
        f"/api/v1/datasources/{source_id}/catalog", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def name_tables(
    client: AsyncClient, token: str, source_id: str, labels: dict[str, str]
) -> dict[str, dict[str, Any]]:
    """Dá nome amigável às tabelas, como um administrador faria; devolve o catálogo por nome."""
    tables = by_name((await catalog(client, token, source_id))["tables"])
    for name, label in labels.items():
        response = await client.patch(
            f"/api/v1/datasources/{source_id}/catalog/tables/{tables[name]['id']}",
            json={"label": label},
            headers=auth_header(token),
        )
        assert response.status_code == 200, response.text
    return tables


def by_name(tables: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {t["name"].lower(): t for t in tables}


# --- PostgreSQL (sempre ligado) -------------------------------------------------------------------


async def test_discovers_the_hr_demo_database(
    client: AsyncClient, session: AsyncSession, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)

    schemas = await client.get(
        f"/api/v1/datasources/{source_id}/schemas", headers=auth_header(admin_token)
    )
    # “folha” só existe com a massa pesada opcional (make demo-pesado).
    hr_only = [s for s in schemas.json() if s["name"] != "folha"]
    assert hr_only == [{"name": "hr", "tables": 4, "views": 0}]

    result = await discover(client, admin_token, source_id, ["hr"])
    assert result["status"] == "ok"
    assert (result["table_count"], result["view_count"], result["column_count"]) == (4, 0, 32)
    assert result["changes"] is None  # primeira descoberta

    current = await catalog(client, admin_token, source_id)
    assert current["last_discovery"]["id"] == result["id"]
    tables = by_name(current["tables"])
    assert set(tables) == {"companies", "departments", "employees", "positions"}
    assert tables["employees"]["comment"] == "Colaboradores"
    assert tables["employees"]["column_count"] == 15

    detail = await client.get(
        f"/api/v1/datasources/{source_id}/catalog/tables/{tables['employees']['id']}",
        headers=auth_header(admin_token),
    )
    employees = detail.json()
    columns = {c["name"]: c for c in employees["columns"]}
    assert columns["id"]["primary_key"] is True
    assert columns["registration_number"]["comment"] == "Matrícula"
    assert columns["salary"]["data_type"] == "NUMERIC(12, 2)"
    assert columns["manager_id"]["nullable"] is True
    references = {
        (r["to_table_name"], tuple(p["from_column"]["name"] for p in r["pairs"]))
        for r in employees["references"]
    }
    assert references == {
        ("companies", ("company_id",)),
        ("departments", ("department_id",)),
        ("employees", ("manager_id",)),
        ("positions", ("position_id",)),
    }
    assert all(r["origin"] == "declared" and r["enabled"] for r in employees["references"])
    # Quem aponta para "employees": ela mesma (gestor).
    assert [r["from_table_name"] for r in employees["referenced_by"]] == ["employees"]

    listed = await client.get("/api/v1/datasources", headers=auth_header(admin_token))
    assert listed.json()[0]["discovered_table_count"] == 4

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "datasource.discovered"))
    assert event is not None
    assert event.details["tables"] == 4


async def test_rediscovery_reports_what_changed(
    client: AsyncClient, session: AsyncSession, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])

    # Simula mudanças no banco alterando o catálogo guardado (o banco fictício é compartilhado).
    tables = {t.name: t for t in await session.scalars(select(CatalogTable))}
    employees = tables["employees"]
    await session.execute(
        update(CatalogColumn)
        .where(CatalogColumn.table_id == employees.id, CatalogColumn.name == "salary")
        .values(data_type="INTEGER")
    )
    email = await session.scalar(
        select(CatalogColumn).where(
            CatalogColumn.table_id == employees.id, CatalogColumn.name == "email"
        )
    )
    assert email is not None
    await session.delete(email)
    session.add(
        CatalogColumn(
            organization_id=employees.organization_id,
            table_id=employees.id,
            name="antiga",
            position=99,
            data_type="TEXT",
            logical_type="text",
            nullable=True,
            primary_key=False,
        )
    )
    session.add(
        CatalogTable(
            organization_id=employees.organization_id,
            data_source_id=employees.data_source_id,
            schema_name="hr",
            name="ferias",
            kind="table",
        )
    )
    await session.execute(
        update(CatalogTable).where(CatalogTable.name == "positions").values(name="cargos_old")
    )
    await session.flush()

    result = await discover(client, admin_token, source_id, ["hr"])
    changes = result["changes"]
    assert sorted(changes["added_tables"]) == ["hr.positions"]
    assert sorted(changes["removed_tables"]) == ["hr.cargos_old", "hr.ferias"]
    assert changes["added_columns"] == ["hr.employees.email"]
    assert changes["removed_columns"] == ["hr.employees.antiga"]
    assert changes["changed_columns"] == [
        {"column": "hr.employees.salary", "before": "INTEGER", "after": "NUMERIC(12, 2)"}
    ]

    # O que sumiu continua no catálogo, marcado, e vai para o fim da lista.
    current = await catalog(client, admin_token, source_id)
    assert [t["name"] for t in current["tables"] if t["removed"]] == ["cargos_old", "ferias"]
    detail = await client.get(
        f"/api/v1/datasources/{source_id}/catalog/tables/{employees.id}",
        headers=auth_header(admin_token),
    )
    removed = [c["name"] for c in detail.json()["columns"] if c["removed"]]
    assert removed == ["antiga"]

    # Nada mudou desde então: descoberta seguinte sem diferenças.
    again = await discover(client, admin_token, source_id, ["hr"])
    assert again["changes"]["added_tables"] == again["changes"]["removed_tables"] == []


async def test_connection_problems_are_reported_as_a_failed_discovery(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    source_id = await create_source(client, admin_token, {**hr_demo, "password": "errada"})

    schemas = await client.get(
        f"/api/v1/datasources/{source_id}/schemas", headers=auth_header(admin_token)
    )
    assert schemas.status_code == 422
    assert schemas.json()["error"]["code"] == "source_unavailable"
    assert schemas.json()["error"]["message"] == "Usuário ou senha incorretos."

    result = await discover(client, admin_token, source_id, ["hr"])
    assert result["status"] == "error"
    assert result["error_category"] == "auth_failed"
    assert (await catalog(client, admin_token, source_id))["tables"] == []


async def test_too_many_tables_asks_for_a_smaller_scope(
    client: AsyncClient,
    admin_token: str,
    hr_demo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(catalog_service, "MAX_OBJECTS", 3)
    source_id = await create_source(client, admin_token, hr_demo)
    result = await discover(client, admin_token, source_id, ["hr"])
    assert result["status"] == "error"
    assert result["error_category"] == "too_many_objects"
    assert "Escolha menos áreas" in result["error_message"]


async def test_large_schemas_are_read_in_batches(
    client: AsyncClient,
    admin_token: str,
    hr_demo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Um ERP tem milhares de tabelas num schema; o SQL Server aceita 2.100 parâmetros.
    monkeypatch.setattr(discovery_module, "REFLECT_BATCH", 1)
    source_id = await create_source(client, admin_token, hr_demo)
    result = await discover(client, admin_token, source_id, ["hr"])
    assert (result["table_count"], result["column_count"]) == (4, 32)
    tables = by_name((await catalog(client, admin_token, source_id))["tables"])
    assert tables["employees"]["comment"] == "Colaboradores"
    detail = await client.get(
        f"/api/v1/datasources/{source_id}/catalog/tables/{tables['employees']['id']}",
        headers=auth_header(admin_token),
    )
    assert len(detail.json()["references"]) == 4
    assert any(c["primary_key"] for c in detail.json()["columns"])


async def test_pointing_the_source_to_another_database_asks_for_a_new_discovery(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])
    url = f"/api/v1/datasources/{source_id}"
    body = {k: v for k, v in hr_demo.items() if k != "password"}

    # Só o nome: a descoberta continua valendo.
    renamed = await client.put(url, json={**body, "name": "RH"}, headers=auth_header(admin_token))
    assert renamed.json()["discovered_at"] is not None

    # Outro banco: as tabelas são do anterior.
    moved = await client.put(
        url, json={**body, "name": "RH", "database": "outro"}, headers=auth_header(admin_token)
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["discovered_at"] is None
    assert moved.json()["discovered_table_count"] is None
    # O catálogo fica até a próxima descoberta (as telas avisam).
    assert len((await catalog(client, admin_token, source_id))["tables"]) == 4


async def test_scope_change_drops_tables_outside_the_scope(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])
    result = await discover(client, admin_token, source_id, ["public"])
    # Tirar uma área do escopo não é "sumiu do banco": nada de diferenças, só sai do catálogo.
    assert result["changes"]["removed_tables"] == []
    assert (await catalog(client, admin_token, source_id))["tables"] == []


@pytest.mark.parametrize(
    ("role", "can_read", "can_discover"), [("analyst", 200, 403), ("viewer", 403, 403)]
)
async def test_roles(
    client: AsyncClient,
    make_user: UserFactory,
    admin_token: str,
    hr_demo: dict[str, Any],
    role: str,
    can_read: int,
    can_discover: int,
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)
    token = await login(client, (await make_user(role=role)).email)
    url = f"/api/v1/datasources/{source_id}"
    assert (await client.get(f"{url}/catalog", headers=auth_header(token))).status_code == can_read
    response = await client.post(
        f"{url}/discover", json={"schemas": ["hr"]}, headers=auth_header(token)
    )
    assert response.status_code == can_discover
    assert (await client.get(f"{url}/schemas", headers=auth_header(token))).status_code == 403


async def test_other_organization_cannot_see_the_catalog(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin_token: str,
    hr_demo: dict[str, Any],
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])
    table_id = (await catalog(client, admin_token, source_id))["tables"][0]["id"]

    other = Organization(name="Concorrente", slug="concorrente-catalogo")
    session.add(other)
    await session.flush()
    token = await login(client, (await make_user(role="admin", org=other)).email)
    url = f"/api/v1/datasources/{source_id}"
    for response in (
        await client.get(f"{url}/catalog", headers=auth_header(token)),
        await client.get(f"{url}/catalog/tables/{table_id}", headers=auth_header(token)),
        await client.get(f"{url}/schemas", headers=auth_header(token)),
        await client.post(f"{url}/discover", json={"schemas": ["hr"]}, headers=auth_header(token)),
    ):
        assert response.status_code == 404


async def test_invalid_scope(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    source_id = await create_source(client, admin_token, hr_demo)
    response = await client.post(
        f"/api/v1/datasources/{source_id}/discover",
        json={"schemas": []},
        headers=auth_header(admin_token),
    )
    assert response.status_code == 422


# --- Tipos simples --------------------------------------------------------------------------------


def test_logical_types() -> None:
    from sqlalchemy import types as t
    from sqlalchemy.dialects import mssql, mysql, oracle

    assert logical_type("postgresql", t.VARCHAR(10)) == "text"
    assert logical_type("postgresql", t.NUMERIC(12, 2)) == "decimal"
    number = oracle.NUMBER(10, 0)  # type: ignore[no-untyped-call]
    assert logical_type("oracle", number) == "integer"
    decimal = oracle.NUMBER(12, 2)  # type: ignore[no-untyped-call]
    assert logical_type("oracle", decimal) == "decimal"
    assert logical_type("oracle", oracle.DATE()) == "date"
    assert logical_type("oracle", oracle.TIMESTAMP()) == "datetime"
    assert logical_type("mssql", mssql.BIT()) == "boolean"
    datetime2 = mssql.DATETIME2()  # type: ignore[no-untyped-call]
    assert logical_type("mssql", datetime2) == "datetime"
    assert logical_type("mssql", mssql.UNIQUEIDENTIFIER()) == "text"
    assert logical_type("mysql", mysql.TINYINT()) == "integer"
    assert logical_type("mysql", mysql.LONGBLOB()) == "binary"
    assert logical_type("postgresql", t.JSON()) == "other"


# --- Os outros bancos (quando ligados) -------------------------------------------------------


async def test_discovery_is_the_same_in_every_database(
    client: AsyncClient, admin_token: str, demo_engine: DemoEngine
) -> None:
    source_id = await create_source(client, admin_token, demo_engine.connection())
    schemas = await client.get(
        f"/api/v1/datasources/{source_id}/schemas", headers=auth_header(admin_token)
    )
    assert schemas.status_code == 200, schemas.text
    hr = [s for s in schemas.json() if s["tables"] == 4]
    assert len(hr) == 1, schemas.json()

    result = await discover(client, admin_token, source_id, [hr[0]["name"]])
    assert result["status"] == "ok", result
    assert (result["table_count"], result["column_count"]) == (4, 32)

    tables = by_name((await catalog(client, admin_token, source_id))["tables"])
    assert tables["employees"]["comment"] == "Colaboradores"
    links = set()
    for name, table in tables.items():
        detail = (
            await client.get(
                f"/api/v1/datasources/{source_id}/catalog/tables/{table['id']}",
                headers=auth_header(admin_token),
            )
        ).json()
        columns = {c["name"].lower(): c for c in detail["columns"]}
        for column, expected in EXPECTED_TYPES.get(name, {}).items():
            assert columns[column]["logical_type"] == expected, (name, column, columns[column])
        assert columns["id"]["primary_key"] is True
        links |= {(name, ref["to_table_name"].lower()) for ref in detail["references"]}
    assert links == EXPECTED_LINKS
