from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.core.config import Settings
from app.datasources.models import DataSource
from app.organizations.models import Organization
from tests.conftest import UserFactory, auth_header, login

pytestmark = pytest.mark.usefixtures("hr_demo")


@pytest.fixture
async def admin_token(client: AsyncClient, make_user: UserFactory) -> str:
    user = await make_user(role="admin")
    return await login(client, user.email)


def payload(hr_demo: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body = {"name": "RH Demo", **hr_demo}
    body.update(overrides)
    return body


async def create(client: AsyncClient, token: str, body: dict[str, Any]) -> Response:
    return await client.post("/api/v1/datasources", json=body, headers=auth_header(token))


async def draft_test(client: AsyncClient, token: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.post("/api/v1/datasources/test", json=body, headers=auth_header(token))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


# --- Tipos disponíveis ------------------------------------------------------------------------


async def test_kinds_catalog(client: AsyncClient, admin_token: str) -> None:
    response = await client.get("/api/v1/datasources/kinds", headers=auth_header(admin_token))
    kinds = {k["kind"]: k for k in response.json()}
    assert list(kinds) == ["postgresql", "sqlserver", "oracle", "mysql", "mariadb"]
    assert kinds["postgresql"] == {
        "kind": "postgresql",
        "label": "PostgreSQL",
        "default_port": 5432,
        "ssl_modes": ["prefer", "require", "disable"],
    }
    assert kinds["sqlserver"]["default_port"] == 1433
    # No Oracle, TCP e TCPS são portas diferentes: não há modo "automático".
    assert kinds["oracle"]["ssl_modes"] == ["disable", "require"]


# --- Criar e testar -----------------------------------------------------------------------------


async def test_create_tests_connection_and_encrypts_password(
    client: AsyncClient, session: AsyncSession, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    response = await create(client, admin_token, payload(hr_demo))
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["status"] == "ok"
    assert body["test"]["ok"] is True
    assert body["test"]["server_version"].startswith("PostgreSQL 17")
    assert body["read_only"] is True  # relatai_reader só tem SELECT
    assert body["has_password"] is True
    assert "password" not in body and "password_encrypted" not in body

    stored = await session.get(DataSource, body["id"])
    assert stored is not None
    assert stored.password_encrypted.startswith("v1:k1:")
    assert hr_demo["password"] not in stored.password_encrypted

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "datasource.created"))
    assert event is not None
    assert event.details["result"] == "ok"
    assert hr_demo["password"] not in str(event.details)


async def test_wrong_password_is_saved_with_friendly_error(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    response = await create(client, admin_token, payload(hr_demo, password="senha-errada"))
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "error"
    assert body["test"]["category"] == "auth_failed"
    assert body["test"]["message"] == "Usuário ou senha incorretos."
    assert body["last_test_message"] == "Usuário ou senha incorretos."


async def test_write_capable_user_is_flagged(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    owner_password = "hr_owner"  # valor de desenvolvimento do .env.example
    result = await draft_test(
        client, admin_token, payload(hr_demo, username="hr_owner", password=owner_password)
    )
    assert result["ok"] is True
    assert result["read_only"] is False


@pytest.mark.parametrize(
    ("overrides", "category"),
    [
        ({"database": "nao_existe"}, "database_not_found"),
        ({"host": "servidor-que-nao-existe.invalid"}, "host_not_found"),
        ({"host": "169.254.169.254"}, "blocked_host"),
        ({"host": "127.0.0.1", "port": 1}, "connection_refused"),
    ],
)
async def test_draft_test_failures(
    client: AsyncClient,
    admin_token: str,
    hr_demo: dict[str, Any],
    overrides: dict[str, Any],
    category: str,
) -> None:
    result = await draft_test(client, admin_token, payload(hr_demo, **overrides))
    assert result["ok"] is False
    assert result["category"] == category
    assert result["message"]


async def test_internal_database_cannot_be_used_as_source(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any], settings: Settings
) -> None:
    internal = make_url(settings.database_url)
    result = await draft_test(
        client,
        admin_token,
        payload(hr_demo, host=internal.host, port=internal.port or 5432, database="relatai"),
    )
    assert result["category"] == "blocked_host"


async def test_draft_test_can_reuse_stored_password(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    created = (await create(client, admin_token, payload(hr_demo))).json()
    body = payload(hr_demo, data_source_id=created["id"])
    body.pop("password")
    assert (await draft_test(client, admin_token, body))["ok"] is True

    body.pop("data_source_id")
    response = await client.post(
        "/api/v1/datasources/test", json=body, headers=auth_header(admin_token)
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "password_required"


# --- Editar, remover, validações --------------------------------------------------------------


async def test_update_keeps_password_and_retests_only_when_connection_changes(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    created = (await create(client, admin_token, payload(hr_demo))).json()
    url = f"/api/v1/datasources/{created['id']}"
    body = payload(hr_demo, name="RH Demo (renomeada)")
    body.pop("password")

    renamed = await client.put(url, json=body, headers=auth_header(admin_token))
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "RH Demo (renomeada)"
    assert renamed.json()["test"] is None  # nada da conexão mudou

    body["database"] = "nao_existe"
    changed = (await client.put(url, json=body, headers=auth_header(admin_token))).json()
    assert changed["test"]["category"] == "database_not_found"
    assert changed["status"] == "error"

    body["database"] = "hr_demo"
    fixed = (await client.put(url, json=body, headers=auth_header(admin_token))).json()
    assert fixed["status"] == "ok"  # senha guardada continuou valendo


async def test_retest_saved_source(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    created = (await create(client, admin_token, payload(hr_demo))).json()
    response = await client.post(
        f"/api/v1/datasources/{created['id']}/test", headers=auth_header(admin_token)
    )
    assert response.status_code == 200
    assert response.json()["test"]["ok"] is True
    assert response.json()["last_tested_at"] is not None


async def test_names_are_unique_per_organization(
    client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]
) -> None:
    assert (await create(client, admin_token, payload(hr_demo))).status_code == 201
    duplicate = await create(client, admin_token, payload(hr_demo))
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "name_taken"


async def test_delete(client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]) -> None:
    created = (await create(client, admin_token, payload(hr_demo))).json()
    url = f"/api/v1/datasources/{created['id']}"
    assert (await client.delete(url, headers=auth_header(admin_token))).status_code == 204
    assert (await client.get(url, headers=auth_header(admin_token))).status_code == 404


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"kind": "oracle", "options": {"ssl_mode": "prefer"}}, 422, "validation_error"),
        ({"host": "SRV01\\RH"}, 422, "validation_error"),
        ({"host": "http://banco.empresa.com"}, 422, "validation_error"),
        ({"port": 70000}, 422, "validation_error"),
        ({"name": ""}, 422, "validation_error"),
    ],
)
async def test_input_validation(
    client: AsyncClient,
    admin_token: str,
    hr_demo: dict[str, Any],
    overrides: dict[str, Any],
    status: int,
    code: str,
) -> None:
    response = await create(client, admin_token, payload(hr_demo, **overrides))
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


# --- Isolamento entre organizações e papéis ------------------------------------------------------


async def test_other_organization_cannot_see_or_touch_sources(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin_token: str,
    hr_demo: dict[str, Any],
) -> None:
    created = (await create(client, admin_token, payload(hr_demo))).json()
    other_org = Organization(name="Concorrente", slug="concorrente-ds")
    session.add(other_org)
    await session.flush()
    outsider = await make_user(role="admin", org=other_org)
    token = await login(client, outsider.email)
    url = f"/api/v1/datasources/{created['id']}"

    assert (await client.get("/api/v1/datasources", headers=auth_header(token))).json() == []
    assert (await client.get(url, headers=auth_header(token))).status_code == 404
    body = payload(hr_demo)
    body.pop("password")
    assert (await client.put(url, json=body, headers=auth_header(token))).status_code == 404
    assert (await client.delete(url, headers=auth_header(token))).status_code == 404
    reuse = await client.post(
        "/api/v1/datasources/test",
        json={**body, "data_source_id": created["id"]},
        headers=auth_header(token),
    )
    assert reuse.status_code == 404  # não dá para usar a senha guardada de outra empresa


@pytest.mark.parametrize(
    ("role", "can_list", "can_create"), [("analyst", 200, 403), ("viewer", 403, 403)]
)
async def test_roles(
    client: AsyncClient,
    make_user: UserFactory,
    hr_demo: dict[str, Any],
    role: str,
    can_list: int,
    can_create: int,
) -> None:
    user = await make_user(role=role)
    token = await login(client, user.email)
    assert (
        await client.get("/api/v1/datasources", headers=auth_header(token))
    ).status_code == can_list
    assert (await create(client, token, payload(hr_demo))).status_code == can_create
