"""Ajustes do catálogo: nomes amigáveis, descrições e "usar nos relatórios"."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.catalog.models import names_from_comment
from app.connectors import discovery as discovery_module
from app.connectors.discovery import DiscoveredColumn, DiscoveredTable
from app.organizations.models import Organization
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import by_name, catalog, create_source, discover


@pytest.fixture
async def admin_token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


async def get_table(client: AsyncClient, token: str, source_id: str, name: str) -> dict[str, Any]:
    table_id = by_name((await catalog(client, token, source_id))["tables"])[name]["id"]
    response = await client.get(
        f"/api/v1/datasources/{source_id}/catalog/tables/{table_id}", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def patch_table(
    client: AsyncClient, token: str, source_id: str, table_id: str, body: dict[str, Any]
) -> Any:
    return await client.patch(
        f"/api/v1/datasources/{source_id}/catalog/tables/{table_id}",
        json=body,
        headers=auth_header(token),
    )


def columns_of(table: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in table["columns"]}


@pytest.fixture
async def hr_source(client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]) -> str:
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])
    return source_id


def test_names_from_comment() -> None:
    assert names_from_comment(None) == (None, None)
    assert names_from_comment("Matrícula.") == ("Matrícula", None)
    assert names_from_comment("...") == (None, None)
    long = "Situação: ACTIVE (ativo), ON_LEAVE (afastado), TERMINATED (desligado)"
    assert names_from_comment(long) == (None, long)


async def test_names_come_from_database_comments(
    client: AsyncClient, admin_token: str, hr_source: str
) -> None:
    tables = by_name((await catalog(client, admin_token, hr_source))["tables"])
    assert tables["employees"]["label"] == "Colaboradores"
    assert tables["employees"]["edited"] is False
    assert tables["employees"]["enabled"] is True

    employees = await get_table(client, admin_token, hr_source, "employees")
    names = {link["to_table_name"]: link["to_table"] for link in employees["references"]}
    assert names["departments"] == "Departamentos"
    columns = columns_of(employees)
    assert columns["registration_number"]["label"] == "Matrícula"
    assert columns["registration_number"]["description"] is None
    # Comentário longo vira descrição; o nome fica o técnico.
    assert columns["status"]["label"] is None
    assert columns["status"]["description"].startswith("Situação: ACTIVE")
    assert columns["id"]["label"] is None  # sem comentário


async def test_edits_survive_rediscovery(
    client: AsyncClient, session: AsyncSession, admin_token: str, hr_source: str
) -> None:
    employees = await get_table(client, admin_token, hr_source, "employees")
    columns = columns_of(employees)
    response = await patch_table(
        client,
        admin_token,
        hr_source,
        employees["id"],
        {
            "label": "  Pessoas   da empresa ",
            "description": "Quem trabalha ou trabalhou aqui",
            "columns": [
                {"id": columns["full_name"]["id"], "label": "Nome"},
                {"id": columns["cpf"]["id"], "enabled": False},
                {"id": columns["status"]["id"], "label": "Situação", "description": None},
                # Volta a usar o nome técnico e a redescoberta não preenche de novo.
                {"id": columns["gender"]["id"], "label": ""},
            ],
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["label"] == "Pessoas da empresa"
    assert updated["edited"] is True
    changed = columns_of(updated)
    assert changed["full_name"]["label"] == "Nome"
    assert changed["full_name"]["edited"] is True
    assert changed["cpf"]["enabled"] is False
    assert changed["cpf"]["edited"] is False  # ligar/desligar não é editar o nome
    assert changed["gender"]["label"] is None

    await discover(client, admin_token, hr_source, ["hr"])
    after = await get_table(client, admin_token, hr_source, "employees")
    assert (after["label"], after["description"]) == (
        "Pessoas da empresa",
        "Quem trabalha ou trabalhou aqui",
    )
    kept = columns_of(after)
    assert kept["full_name"]["label"] == "Nome"
    assert kept["cpf"]["enabled"] is False
    assert (kept["status"]["label"], kept["status"]["description"]) == ("Situação", None)
    assert kept["gender"]["label"] is None
    assert kept["registration_number"]["label"] == "Matrícula"  # não editado: segue o banco

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "catalog.table_updated"))
    assert event is not None
    assert event.details["fields"] == ["description", "label"]
    assert event.details["column_count"] == 4


async def test_nothing_changed_is_not_audited(
    client: AsyncClient, session: AsyncSession, admin_token: str, hr_source: str
) -> None:
    employees = await get_table(client, admin_token, hr_source, "employees")
    response = await patch_table(
        client, admin_token, hr_source, employees["id"], {"label": "Colaboradores"}
    )
    assert response.status_code == 200
    assert response.json()["edited"] is False
    assert (
        await session.scalar(select(AuditLog).where(AuditLog.action == "catalog.table_updated"))
        is None
    )


async def test_names_must_be_unique(client: AsyncClient, admin_token: str, hr_source: str) -> None:
    employees = await get_table(client, admin_token, hr_source, "employees")
    columns = columns_of(employees)

    # Sem ligar para acentos e maiúsculas: "salario mensal" = "Salário mensal".
    response = await patch_table(
        client,
        admin_token,
        hr_source,
        employees["id"],
        {"columns": [{"id": columns["full_name"]["id"], "label": "salario MENSAL"}]},
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "duplicate_label"
    assert error["message"] == "Já existe outro campo com o nome “salario MENSAL”. Escolha outro."
    assert set(error["details"]["ids"]) == {columns["full_name"]["id"], columns["salary"]["id"]}

    # Nem com o nome que outro campo já mostra, nem dois iguais no mesmo pedido.
    for body in (
        [{"id": columns["full_name"]["id"], "label": "e-mail CORPORATIVO"}],
        [
            {"id": columns["full_name"]["id"], "label": "Nome"},
            {"id": columns["email"]["id"], "label": "nome"},
        ],
    ):
        response = await patch_table(
            client, admin_token, hr_source, employees["id"], {"columns": body}
        )
        assert response.json()["error"]["code"] == "duplicate_label"

    # Trocar nomes entre si no mesmo pedido é permitido.
    swap = [
        {"id": columns["birth_date"]["id"], "label": "Data de admissão"},
        {"id": columns["admission_date"]["id"], "label": "Data de nascimento"},
    ]
    response = await patch_table(client, admin_token, hr_source, employees["id"], {"columns": swap})
    assert response.status_code == 200, response.text

    response = await patch_table(
        client, admin_token, hr_source, employees["id"], {"label": "departamentos"}
    )
    assert response.json()["error"]["message"] == (
        "Já existe outra tabela com o nome “departamentos”. Escolha outro."
    )


async def test_invalid_updates(client: AsyncClient, admin_token: str, hr_source: str) -> None:
    employees = await get_table(client, admin_token, hr_source, "employees")
    too_long = await patch_table(
        client, admin_token, hr_source, employees["id"], {"label": "x" * 121}
    )
    assert too_long.status_code == 422
    assert "no máximo 120" in str(too_long.json()["error"]["details"])

    departments = await get_table(client, admin_token, hr_source, "departments")
    other_table_column = departments["columns"][0]["id"]
    response = await patch_table(
        client,
        admin_token,
        hr_source,
        employees["id"],
        {"columns": [{"id": other_table_column, "label": "Outro"}]},
    )
    assert response.status_code == 404


async def test_only_managers_edit_and_only_in_their_organization(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin_token: str,
    hr_source: str,
) -> None:
    employees = await get_table(client, admin_token, hr_source, "employees")
    analyst = await login(client, (await make_user(role="analyst")).email)
    response = await patch_table(client, analyst, hr_source, employees["id"], {"label": "X"})
    assert response.status_code == 403

    other = Organization(name="Concorrente", slug="concorrente-curadoria")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    response = await patch_table(client, outsider, hr_source, employees["id"], {"label": "X"})
    assert response.status_code == 404


async def test_binary_fields_start_disabled_and_repeated_comments_do_not_clash(
    client: AsyncClient,
    admin_token: str,
    hr_demo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def column(name: str, position: int, logical: str, comment: str | None) -> DiscoveredColumn:
        return DiscoveredColumn(name, position, "X", logical, True, False, comment)  # type: ignore[arg-type]

    found = [
        DiscoveredTable(
            schema="hr",
            name="cad_pes",
            kind="table",
            comment="Colaboradores",
            columns=(
                column("cd_emp", 1, "integer", "Código"),
                column("cd_fil", 2, "integer", "Código"),  # ERPs repetem comentários
                column("im_pes", 3, "binary", "Foto"),
            ),
            foreign_keys=(),
        )
    ]
    monkeypatch.setattr(discovery_module, "discover", lambda *args, **kwargs: found)
    source_id = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source_id, ["hr"])

    columns = columns_of(await get_table(client, admin_token, source_id, "cad_pes"))
    assert (columns["cd_emp"]["label"], columns["cd_emp"]["description"]) == ("Código", None)
    assert (columns["cd_fil"]["label"], columns["cd_fil"]["description"]) == (None, "Código")
    assert columns["im_pes"]["enabled"] is False
    assert columns["cd_emp"]["enabled"] is True
