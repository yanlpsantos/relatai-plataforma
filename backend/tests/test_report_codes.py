"""Código do relatório: 1 a 999, único dentro da pasta, sugerido ao criar e editável depois."""

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from tests.conftest import UserFactory, auth_header, login
from tests.test_report_definition import example
from tests.test_saved_reports import URL, admin, source_id  # noqa: F401  (fixtures)

CATEGORIES = "/api/v1/report-categories"


async def create(
    client: AsyncClient,
    token: str,
    source: str,
    name: str,
    category: str,
    code: int | None = None,
) -> Any:
    body: dict[str, Any] = {"name": name, "definition": example(source), "category_id": category}
    if code is not None:
        body["code"] = code
    return await client.post(URL, json=body, headers=auth_header(token))


async def next_code(client: AsyncClient, token: str, category: str) -> int:
    response = await client.get(f"{URL}/next-code?category={category}", headers=auth_header(token))
    assert response.status_code == 200, response.text
    code: int = response.json()["code"]
    return code


async def folders(client: AsyncClient, token: str) -> tuple[str, str, str]:
    """Colaborador, Colaborador › Documentos e Colaborador › Férias."""
    parent = (
        await client.post(CATEGORIES, json={"name": "Colaborador"}, headers=auth_header(token))
    ).json()["categories"][0]["id"]
    for name in ("Documentos", "Férias"):
        await client.post(
            CATEGORIES, json={"name": name, "parent_id": parent}, headers=auth_header(token)
        )
    overview = (await client.get(CATEGORIES, headers=auth_header(token))).json()
    subs = overview["categories"][0]["subcategories"]
    return parent, subs[0]["id"], subs[1]["id"]


async def test_codes_per_folder(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    _, documents, vacations = await folders(client, admin)
    assert await next_code(client, admin, documents) == 1
    first = await create(client, admin, source_id, "Relação de documentos", documents, code=1)
    assert first.status_code == 201, first.text
    # O mesmo código em outra pasta pode.
    other = await create(client, admin, source_id, "Relação de férias", vacations, code=1)
    assert other.json()["code"] == 1
    # Na mesma pasta, não; e fora de 1–999, também não.
    repeated = await create(client, admin, source_id, "Outro", documents, code=1)
    assert repeated.status_code == 409
    assert repeated.json()["error"]["message"] == (
        "O código 001 já é do relatório “Relação de documentos” nesta pasta."
    )
    for bad in (0, 1000):
        response = await create(client, admin, source_id, "Fora", documents, code=bad)
        assert response.status_code == 422
    # Sem código: o próximo livre da pasta.
    auto = await create(client, admin, source_id, "Contratos", documents)
    assert auto.json()["code"] == 2
    assert await next_code(client, admin, vacations) == 2

    # Trocar o código na pasta (não cria versão; fica na auditoria).
    contracts = auto.json()["id"]
    changed = await client.patch(f"{URL}/{contracts}", json={"code": 5}, headers=auth_header(admin))
    assert (changed.json()["code"], changed.json()["current_version"]) == (5, 1)
    clash = await client.patch(f"{URL}/{contracts}", json={"code": 1}, headers=auth_header(admin))
    assert clash.status_code == 409

    # Mover para uma pasta onde o código já existe: vai com o próximo livre de lá.
    doc_id = first.json()["id"]
    moved = await client.patch(
        f"{URL}/{doc_id}", json={"category_id": vacations}, headers=auth_header(admin)
    )
    assert (moved.json()["code"], moved.json()["category"]["id"]) == (2, vacations)
    event = await session.scalar(select(AuditLog).where(AuditLog.action == "report.moved"))
    assert event is not None
    assert event.details["code"] == {"before": 1, "after": 2}
    # Mover pedindo um código que já existe lá: recusado.
    refused = await client.patch(
        f"{URL}/{contracts}",
        json={"category_id": vacations, "code": 1},
        headers=auth_header(admin),
    )
    assert refused.status_code == 409
    # Mover com um código livre: fica com ele.
    chosen = await client.patch(
        f"{URL}/{contracts}",
        json={"category_id": vacations, "code": 7},
        headers=auth_header(admin),
    )
    assert chosen.json()["code"] == 7

    # A cópia fica na mesma pasta, com o próximo livre de lá.
    copy = await client.post(
        f"{URL}/{contracts}/duplicate", json={"name": "Cópia"}, headers=auth_header(admin)
    )
    assert (copy.json()["code"], copy.json()["category"]["id"]) == (8, vacations)

    # Chegando a 999, o primeiro vago.
    last = await create(client, admin, source_id, "Último", documents, code=999)
    assert last.status_code == 201
    assert await next_code(client, admin, documents) == 1

    viewer = await login(client, (await make_user(role="viewer")).email)
    assert (await client.get(f"{URL}/next-code", headers=auth_header(viewer))).status_code == 403


async def test_only_admins_organize_folders(
    client: AsyncClient,
    make_user: UserFactory,
    admin: str,  # noqa: F811
) -> None:
    parent, documents, _ = await folders(client, admin)
    for role in ("developer", "analyst", "viewer"):
        token = await login(client, (await make_user(role=role)).email)
        headers = auth_header(token)
        # Veem as pastas (o menu), mas não mexem nelas.
        assert (await client.get(CATEGORIES, headers=headers)).status_code == 200
        attempts = [
            await client.post(CATEGORIES, json={"name": "X"}, headers=headers),
            await client.patch(f"{CATEGORIES}/{parent}", json={"name": "Y"}, headers=headers),
            await client.put(f"{CATEGORIES}/order", json={"ids": [parent]}, headers=headers),
            await client.get(f"{CATEGORIES}/{documents}/removal", headers=headers),
            await client.delete(f"{CATEGORIES}/{documents}", headers=headers),
        ]
        assert [r.status_code for r in attempts] == [403] * 5, role
