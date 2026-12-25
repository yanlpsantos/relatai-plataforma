"""A logo da empresa vem do banco, sem cadastro nem configuração: o RelatAI acha a tabela (no
ERP fictício, a `cad_logo`: uma logo por empresa, guardada em BMP) e busca quando alguém pede
— ao Copilot (“coloque a logo da empresa no fundo do relatório com 50%”) ou no editor."""

import io
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.models import AuditLog
from app.audit.service import ClientInfo
from app.copilot.apply import apply_operations
from app.copilot.catalog_view import load_catalog_view
from app.copilot.fake import FakeProvider
from app.copilot.operations import parse_operation
from app.copilot.provider import AIResult, ToolCall
from app.copilot.service import CopilotService
from app.core.rate_limit import RateLimiter
from app.datasources.models import DataSource
from app.images.database_logo import DatabaseLogos, NotALogoError, find_place, to_png
from app.images.models import DatabaseLogo
from app.users.models import User
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover, name_tables
from tests.test_copilot_operations import blank

_ROBOT = ClientInfo(ip_address=None, user_agent="teste")


def test_qualquer_imagem_vira_png_reduzido() -> None:
    raw = io.BytesIO()
    Image.new("RGB", (2400, 600), "navy").save(raw, format="BMP")
    png = to_png(raw.getvalue())
    assert png.data.startswith(b"\x89PNG") and (png.width, png.height) == (1200, 300)
    for bad in (b"", b"isto nao e imagem", b"\x00" * 100):
        with pytest.raises(NotALogoError):
            to_png(bad)


async def _link_companies(client: AsyncClient, token: str, source: str) -> None:
    """Dá nome às empresas e liga as logos a elas, como um administrador faria."""
    tables = await name_tables(client, token, source, {"cad_emp": "Empresas"})
    headers = auth_header(token)
    company = f"/api/v1/datasources/{source}/catalog/tables/{tables['cad_emp']['id']}"
    columns = (await client.get(company, headers=headers)).json()["columns"]
    [trade_name] = [column["id"] for column in columns if column["name"] == "nm_fan"]
    named = await client.patch(
        company,
        json={"columns": [{"id": trade_name, "label": "Nome fantasia"}]},
        headers=headers,
    )
    assert named.status_code == 200, named.text
    linked = await client.post(
        f"/api/v1/datasources/{source}/catalog/relationships",
        json={
            "from_table_id": tables["cad_logo"]["id"],
            "to_table_id": tables["cad_emp"]["id"],
            "pairs": [{"from_column": "cd_emp", "to_column": "cd_emp"}],
        },
        headers=headers,
    )
    assert linked.status_code == 201, linked.text


async def _source(
    client: AsyncClient, make_user: UserFactory, connection: dict[str, Any], *, linked: bool
) -> tuple[User, str, str]:
    admin = await make_user(role="admin")
    token = await login(client, admin.email)
    source = await create_source(client, token, connection)
    await discover(client, token, source, ["erp"])
    if linked:
        await _link_companies(client, token, source)
    return admin, token, source


async def test_acha_e_busca_as_logos_de_cada_empresa(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    erp_demo: dict[str, Any],
) -> None:
    _, token, source = await _source(client, make_user, erp_demo, linked=False)
    headers = auth_header(token)
    # Sem nenhum nome no catálogo, o nome técnico basta.
    place = await find_place(session, uuid.UUID(source))
    assert place is not None
    assert (place.origin, place.key_column) == ("erp.cad_logo.im_logo", "cd_emp")
    url = f"/api/v1/datasources/{source}/logos"
    found = (await client.get(url, headers=headers)).json()
    assert (found["origin"], found["problem"]) == ("erp.cad_logo", None)
    assert [(lg["key"], lg["label"]) for lg in found["logos"]] == [
        ("1", "Empresa 1"),
        ("2", "Empresa 2"),
    ]
    content = await client.get(
        f"/api/v1/images/{found['logos'][0]['image_id']}/content", headers=headers
    )
    assert content.content.startswith(b"\x89PNG")  # o BMP do banco virou PNG

    # Com a ligação logos → Empresas, o rótulo é o nome fantasia (ao buscar de novo; a cópia
    # vale por um dia).
    await _link_companies(client, token, source)
    cached = (await client.get(url, headers=headers)).json()
    assert [lg["label"] for lg in cached["logos"]] == ["Empresa 1", "Empresa 2"]
    fresh = (await client.get(url, params={"refresh": "true"}, headers=headers)).json()
    assert [lg["label"] for lg in fresh["logos"]] == ["Aurora", "Boreal"]
    assert fresh["logos"][0]["image_id"] == found["logos"][0]["image_id"]  # a mesma imagem
    query = select(AuditLog.action).where(AuditLog.action == "logo.fetched")
    assert len(list(await session.scalars(query))) == 2

    analyst = auth_header(await login(client, (await make_user(role="viewer")).email))
    assert (await client.get(url, headers=analyst)).status_code == 403


async def test_banco_sem_tabela_de_logo(
    client: AsyncClient, make_user: UserFactory, hr_demo: dict[str, Any]
) -> None:
    token = await login(client, (await make_user(role="admin")).email)
    source = await create_source(client, token, hr_demo)
    await discover(client, token, source, ["hr"])
    found = (
        await client.get(f"/api/v1/datasources/{source}/logos", headers=auth_header(token))
    ).json()
    assert found == {"origin": None, "problem": None, "logos": []}


def _watermark(**extra: Any) -> AIResult:
    call = ToolCall("c1", "set_watermark", {"opacity_pct": 50, **extra})
    return AIResult(text="Proponho a logo no fundo.", tool_calls=(call,), model="fake")


async def test_pedir_ao_copilot_busca_a_logo_no_banco(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
    settings: Any,
    erp_demo: dict[str, Any],
) -> None:
    """“Coloque a logo da empresa no fundo do relatório com 50%”: o Copilot acha a tabela,
    busca a imagem (a primeira vez) e propõe a marca d’água — sem ninguém ter configurado nada."""
    admin, _, source = await _source(client, make_user, erp_demo, linked=True)
    logos = DatabaseLogos(session, settings, admin, client=_ROBOT)
    fake = FakeProvider([_watermark(), _watermark(company="Boreal")])
    service = CopilotService(
        session,
        fake,
        organization_id=admin.organization_id,
        user_id=admin.id,
        limiter=RateLimiter(session_factory, enabled=False),
        daily_max=100,
        logos=lambda source_id, fetch: logos.get(source_id, fetch=fetch),
    )
    # Um relatório de colaboradores (só com o nome), como estaria no editor.
    catalog = await load_catalog_view(session, admin.organization_id, uuid.UUID(source))
    start = [
        parse_operation("set_base_table", {"table": "erp.cad_pes"}),
        parse_operation("add_column", {"field": {"column": "nm_pes"}}),
    ]
    empty = blank(source)
    empty["data"]["datasets"][0]["root"] = None
    doc, _ = apply_operations(empty, start, catalog)
    steps: list[str] = []
    reply = await service.suggest(
        doc, "Coloque a logo da empresa no fundo do relatório com 50%", on_step=steps.append
    )
    assert reply.status == "proposal", reply.message
    assert "Buscando a logo da empresa no banco" in steps
    # A IA soube de onde vem a logo antes de pedir.
    assert "Logo da empresa: no banco (erp.cad_logo)" in fake.calls[0].system
    rows = await session.scalars(
        select(DatabaseLogo).where(DatabaseLogo.data_source_id == uuid.UUID(source))
    )
    [first, second] = sorted(rows, key=lambda row: row.key_value)
    assert reply.definition is not None
    assert reply.definition["page"]["watermark"] == {
        "image_id": str(first.image_id),
        "opacity_pct": 50,
        "width_pct": 60,
    }
    assert reply.summaries == [
        "Marca d’água com a logo da Aurora no centro das páginas, forte (50%), ocupando "
        "60% da largura"
    ]

    # Da segunda vez a IA já recebe a lista das empresas e escolhe pelo nome.
    reply = await service.suggest(doc, "Use a logo da Boreal no fundo, com 50%")
    assert "1 = Aurora; 2 = Boreal" in fake.calls[1].system
    assert reply.definition is not None
    assert reply.definition["page"]["watermark"]["image_id"] == str(second.image_id)


async def test_banco_fora_do_ar_a_ia_explica(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
    settings: Any,
    erp_demo: dict[str, Any],
) -> None:
    admin, _, source = await _source(client, make_user, erp_demo, linked=True)
    await session.execute(
        update(DataSource).where(DataSource.id == uuid.UUID(source)).values(port=1)
    )
    await session.commit()
    logos = DatabaseLogos(session, settings, admin, client=_ROBOT)
    found = await logos.get(uuid.UUID(source), fetch=True)
    assert found.origin == "erp.cad_logo" and found.items == ()
    assert found.problem is not None and found.problem.startswith("não foi possível ler o banco")
