"""Testes de invasão internos (o que um atacante tentaria contra a API).

Varrem **todas** as rotas, para que uma rota nova já nasça coberta:

- só as rotas da lista `PUBLIC` respondem sem login;
- cada permissão exigida é de fato cobrada (um Visualizador recebe 403 no que não pode);
- com os identificadores de recursos de **outra** organização, nenhuma rota devolve dados nem
  executa nada (404 ou 422 — nunca 2xx, 403 ou 500);
- campos que não pertencem ao pedido (ex.: `organization_id`) são ignorados;
- corpo grande demais é recusado antes de ser lido inteiro; o PDF não busca endereços externos.
"""

import io
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.copilot.models import CopilotConversation, CopilotProposal
from app.core.config import Settings
from app.organizations.models import Organization
from app.permissions.catalog import SYSTEM_ROLES, Permission, SystemRole
from app.permissions.models import Role, RolePermission, UserRole
from app.reports.models import ReportCategory
from app.reports.pdf import embedded_only
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example

PUBLIC = {
    "GET /api/v1/health/live",
    "GET /api/v1/health/ready",
    "POST /api/v1/auth/login",
    "POST /api/v1/auth/refresh",
    "POST /api/v1/auth/logout",
    "GET /api/v1/auth/config",
    "POST /api/v1/auth/signup",
    "POST /api/v1/auth/verify-email",
    "POST /api/v1/auth/resend-verification",
    "POST /api/v1/auth/password/forgot",
    "POST /api/v1/auth/password/reset/check",
    "POST /api/v1/auth/password/reset",
    "POST /api/v1/auth/invitation/check",
    "POST /api/v1/auth/invitation/accept",
}


def _routes(app: FastAPI) -> Iterator[tuple[str, str, APIRoute]]:
    """(método, caminho completo, rota) de cada rota da API."""

    def walk(routes: list[Any], prefixes: list[str]) -> Iterator[tuple[str, APIRoute]]:
        for route in routes:
            if isinstance(route, APIRoute):
                # O caminho da rota já traz o prefixo do próprio roteador; somam-se os de cima.
                yield "".join(prefixes[:-1]) + route.path, route
            elif hasattr(route, "original_router"):
                router = route.original_router
                yield from walk(router.routes, [*prefixes, router.prefix])

    for path, route in walk(app.routes, [""]):
        for method in sorted(route.methods or ()):
            yield method, path, route


def _dependencies(route: APIRoute) -> list[Any]:
    found: list[Any] = []

    def walk(dependant: Any) -> None:
        for sub in dependant.dependencies:
            found.append(sub.call)
            walk(sub)

    walk(route.dependant)
    return found


def _authenticated(route: APIRoute) -> bool:
    return any(getattr(c, "__name__", "") == "get_current_principal" for c in _dependencies(route))


def _required(route: APIRoute) -> set[str]:
    """As permissões cobradas por `require_permission` (lidas da própria dependência)."""
    required: set[str] = set()
    for call in _dependencies(route):
        for cell in getattr(call, "__closure__", None) or ():
            value = cell.cell_contents
            if isinstance(value, tuple) and value and all(isinstance(v, Permission) for v in value):
                required |= {p.value for p in value}
    return required


def _fill(path: str, ids: dict[str, str]) -> str:
    for name, value in ids.items():
        path = path.replace("{" + name + "}", value)
    return path


async def _call(client: AsyncClient, method: str, path: str, token: str | None) -> int:
    headers = auth_header(token) if token else {}
    body: dict[str, Any] | None = {} if method in {"POST", "PUT", "PATCH"} else None
    response = await client.request(method, path, json=body, headers=headers)
    return response.status_code


# --- Inventário -----------------------------------------------------------------------------------


def test_o_inventario_bate_com_o_openapi(app: FastAPI) -> None:
    listed = {f"{method} {path}" for method, path, _ in _routes(app)}
    documented = {
        f"{method.upper()} {path}"
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert listed == documented


def test_so_as_rotas_esperadas_sao_publicas(app: FastAPI) -> None:
    public = {f"{m} {p}" for m, p, route in _routes(app) if not _authenticated(route)}
    assert public == PUBLIC


async def test_sem_login_toda_rota_protegida_recusa(app: FastAPI, client: AsyncClient) -> None:
    ids = {name: str(uuid.uuid4()) for name in ID_PARAMS} | {"kind": "pdf"}
    refused = {}
    for method, path, _route in _routes(app):
        if f"{method} {path}" in PUBLIC:
            continue
        status = await _call(client, method, _fill(path, ids), None)
        if status != 401:
            refused[f"{method} {path}"] = status
    assert refused == {}


async def test_cada_permissao_e_cobrada(
    app: FastAPI, client: AsyncClient, make_user: UserFactory
) -> None:
    """Um Visualizador (rodar e exportar) recebe 403 em toda rota que pede outra permissão."""
    viewer = {p.value for p in SYSTEM_ROLES[SystemRole.VIEWER][2]}
    token = await login(client, (await make_user(role="viewer")).email)
    ids = {name: str(uuid.uuid4()) for name in ID_PARAMS} | {"kind": "pdf"}
    wrong = {}
    for method, path, route in _routes(app):
        required = _required(route)
        if not required or required <= viewer:
            continue
        status = await _call(client, method, _fill(path, ids), token)
        if status != 403:
            wrong[f"{method} {path}"] = status
    assert wrong == {}


# --- Outra organização ----------------------------------------------------------------------------

ID_PARAMS = (
    "data_source_id",
    "table_id",
    "relationship_id",
    "column_id",
    "report_id",
    "category_id",
    "image_id",
    "user_id",
    "conversation_id",
    "proposal_id",
)


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "teal").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
async def victim(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    hr_demo: dict[str, Any],
) -> dict[str, str]:
    """Uma organização com um recurso de cada tipo (a vítima)."""
    admin = await make_user(full_name="Vítima Admin")
    token = await login(client, admin.email)
    headers = auth_header(token)
    source_id = await create_source(client, token, hr_demo)
    await discover(client, token, source_id, ["hr"])
    categories = await client.post(
        "/api/v1/report-categories", json={"name": "Secreta"}, headers=headers
    )
    category_id = next(c["id"] for c in categories.json()["categories"] if c["name"] == "Secreta")
    report = await client.post(
        "/api/v1/reports",
        json={"name": "Salários", "category_id": category_id, "definition": example(source_id)},
        headers=headers,
    )
    assert report.status_code == 201, report.text
    image = await client.post(
        "/api/v1/images",
        content=_png(),
        headers={**headers, "Content-Type": "image/png", "X-Filename": "logo.png"},
    )
    assert image.status_code == 201, image.text
    table = await session.scalar(select(CatalogTable).where(CatalogTable.name == "employees"))
    assert table is not None
    column = await session.scalar(
        select(CatalogColumn).where(CatalogColumn.table_id == table.id).limit(1)
    )
    relationship = await session.scalar(select(CatalogRelationship).limit(1))
    assert column is not None and relationship is not None
    conversation = CopilotConversation(
        organization_id=admin.organization_id, user_id=admin.id, report_id=None
    )
    session.add(conversation)
    await session.flush()
    proposal = CopilotProposal(
        organization_id=admin.organization_id,
        conversation_id=conversation.id,
        report_id=None,
        base_version=None,
        operations=[],
        summaries=[],
        definition=example(source_id),
        status="pending",
    )
    session.add(proposal)
    await session.commit()
    return {
        "data_source_id": source_id,
        "table_id": str(table.id),
        "relationship_id": str(relationship.id),
        "column_id": str(column.id),
        "report_id": report.json()["id"],
        "category_id": category_id,
        "image_id": image.json()["id"],
        "user_id": str(admin.id),
        "conversation_id": str(conversation.id),
        "proposal_id": str(proposal.id),
        "kind": "pdf",
    }


async def test_outra_organizacao_nao_alcanca_nada(
    app: FastAPI,
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    victim: dict[str, str],
) -> None:
    attacker_org = Organization(name="Atacante", slug=f"atacante-{uuid.uuid4().hex[:8]}")
    session.add(attacker_org)
    await session.flush()
    token = await login(client, (await make_user(org=attacker_org, role="admin")).email)
    leaked = {}
    for method, path, _route in _routes(app):
        if "{" not in path:
            continue
        status = await _call(client, method, _fill(path, victim), token)
        # 404: não existe para quem pede. 422: o pedido nem chegou a procurar o recurso.
        if status not in {404, 422}:
            leaked[f"{method} {path}"] = status
    assert leaked == {}


async def test_campos_extras_sao_ignorados(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, organization: Organization
) -> None:
    """Mandar `organization_id` de outra organização no corpo não muda de quem é o recurso."""
    other = Organization(name="Outra", slug=f"outra-{uuid.uuid4().hex[:8]}")
    session.add(other)
    await session.flush()
    token = await login(client, (await make_user()).email)
    response = await client.post(
        "/api/v1/report-categories",
        json={"name": "Infiltrada", "organization_id": str(other.id)},
        headers=auth_header(token),
    )
    assert response.status_code == 200
    names = [c["name"] for c in response.json()["categories"]]
    assert "Infiltrada" in names
    created = await session.scalar(
        select(ReportCategory).where(ReportCategory.name == "Infiltrada")
    )
    assert created is not None and created.organization_id == organization.id


async def test_copilot_exige_a_permissao_do_copilot(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, organization: Organization
) -> None:
    """Quem monta relatórios mas não tem `copilot:use` não usa o Copilot."""
    role = Role(organization_id=organization.id, key="sem_ia", name="Sem IA", description="")
    session.add(role)
    await session.flush()
    session.add(RolePermission(role_id=role.id, permission_code=Permission.REPORT_CREATE.value))
    user = await make_user(role=None)
    session.add(UserRole(user_id=user.id, role_id=role.id))
    await session.commit()
    token = await login(client, user.email)
    status = await client.get("/api/v1/copilot/status", headers=auth_header(token))
    assert status.json()["available"] is False
    opened = await client.post(
        "/api/v1/copilot/conversations", json={"report_id": None}, headers=auth_header(token)
    )
    assert opened.status_code == 403
    assert opened.json()["error"]["details"]["missing_permissions"] == ["copilot:use"]


# --- Limites --------------------------------------------------------------------------------------


async def test_corpo_grande_demais(client: AsyncClient, app: FastAPI) -> None:
    limit = app.state.settings.max_request_bytes
    declared = await client.post(
        "/api/v1/auth/login",
        content=b"{" + b" " * limit + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert (declared.status_code, declared.json()["error"]["code"]) == (413, "request_too_large")

    async def chunks() -> Any:  # sem Content-Length: contado enquanto chega
        for _ in range(limit // 65536 + 2):
            yield b" " * 65536

    streamed = await client.post(
        "/api/v1/auth/login", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert streamed.status_code == 413


def test_pdf_nao_busca_enderecos_externos() -> None:
    fetcher = embedded_only()
    for url in (
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "https://example.com/x.png",
    ):
        with pytest.raises(ValueError, match="disallowed protocol"):
            fetcher.fetch(url)
    assert fetcher.fetch("data:text/plain;base64,b2k=").read() == b"oi"


def test_redes_permitidas_para_os_bancos() -> None:
    import ipaddress

    from app.connectors.network import BlockedHostError, NetworkPolicy

    policy = NetworkPolicy(allowed_networks=(ipaddress.ip_network("10.20.0.0/16"),))
    policy._check(ipaddress.ip_address("10.20.3.4"), 5432)
    for outside in ("10.21.0.1", "192.168.0.10", "169.254.169.254"):
        with pytest.raises(BlockedHostError):
            policy._check(ipaddress.ip_address(outside), 5432)
    # Mesmo dentro das redes permitidas, metadados de nuvem continuam bloqueados.
    cloud = NetworkPolicy(allowed_networks=(ipaddress.ip_network("169.254.0.0/16"),))
    with pytest.raises(BlockedHostError):
        cloud._check(ipaddress.ip_address("169.254.169.254"), 80)
    with pytest.raises(ValueError, match="não é uma rede"):
        Settings(_env_file=None, datasource_allowed_networks=["10.0.0.0/8", "banco-x"])


def test_em_producao_o_cadastro_publico_comeca_desligado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RELATAI_SIGNUP_ENABLED", raising=False)
    safe = {
        "env": "production",
        "jwt_secret": "x" * 40,
        "cookie_secure": True,
        "enable_api_docs": False,
        "email_backend": "smtp",
        "encryption_key": "L5kq9cJ5c0Yd2bXH8Q4tq3Zt9xq0wq8b8H3dWq0yK8E=",
        "app_base_url": "https://relatai.example.com",
    }
    assert Settings(_env_file=None, **safe).signup_enabled is False  # type: ignore[arg-type]
    assert Settings(_env_file=None, **safe, signup_enabled=True).signup_enabled is True  # type: ignore[arg-type]
    assert Settings(_env_file=None).signup_enabled is True  # desenvolvimento
