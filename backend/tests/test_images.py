"""Biblioteca de imagens da organização e o bloco de imagem do relatório."""

import io
import struct
import uuid
import zlib
from typing import Any

import pytest
from httpx import AsyncClient
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.images import content as content_module
from app.organizations.models import Organization
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example
from tests.test_saved_reports import create

URL = "/api/v1/images"


def png(width: int = 3, height: int = 2, seed: int = 0) -> bytes:
    """PNG de verdade (RGB), pequeno."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + bytes([seed % 256, 0, 0]) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def jpeg(width: int = 40, height: int = 30) -> bytes:
    """Cabeçalhos de um JPEG (SOI, APP0, SOF0 com o tamanho, EOI) — o que a conferência lê."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


@pytest.fixture
async def admin(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


async def upload(
    client: AsyncClient,
    token: str,
    data: bytes,
    content_type: str = "image/png",
    name: str = "logo.png",
) -> Any:
    return await client.post(
        URL,
        params={"name": name},
        content=data,
        headers={**auth_header(token), "Content-Type": content_type},
    )


async def test_upload_list_and_serve(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, admin: str
) -> None:
    response = await upload(client, admin, png(), name="C:\\fotos\\Logo da empresa.png")
    assert response.status_code == 201, response.text
    image = response.json()
    assert (image["name"], image["content_type"], image["width"], image["height"]) == (
        "Logo da empresa.png",
        "image/png",
        3,
        2,
    )
    photo = await upload(client, admin, jpeg(), "image/jpeg", "foto.jpg")
    assert (photo.json()["width"], photo.json()["height"]) == (40, 30)

    # A mesma imagem de novo é reaproveitada.
    again = await upload(client, admin, png(), name="outro nome.png")
    assert again.json()["id"] == image["id"]
    listing = await client.get(URL, headers=auth_header(admin))
    assert sorted(i["name"] for i in listing.json()) == ["Logo da empresa.png", "foto.jpg"]

    # Quem só roda relatórios vê a imagem, mas não envia nem lista a biblioteca.
    viewer = await login(client, (await make_user(role="viewer")).email)
    served = await client.get(f"{URL}/{image['id']}/content", headers=auth_header(viewer))
    assert served.status_code == 200
    assert served.content == png()
    assert served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == "default-src 'none'"
    assert (await upload(client, viewer, png(seed=9))).status_code == 403
    assert (await client.get(URL, headers=auth_header(viewer))).status_code == 403

    events = list(
        await session.scalars(select(AuditLog).where(AuditLog.action == "image.uploaded"))
    )
    assert len(events) == 2
    assert events[0].details["name"] == "Logo da empresa.png"


@pytest.mark.parametrize(
    ("data", "content_type", "status", "message"),
    [
        (b"<svg onload=alert(1)>", "image/svg+xml", 422, "Envie uma imagem PNG ou JPEG."),
        (b"texto qualquer", "image/png", 422, "Envie uma imagem PNG ou JPEG."),
        (png()[:-12], "image/png", 422, "O arquivo PNG está incompleto ou corrompido."),
        (jpeg()[:-2], "image/jpeg", 422, "O arquivo JPEG está incompleto ou corrompido."),
        (png(), "image/jpeg", 422, "O tipo do arquivo não confere com o conteúdo."),
        (png(width=9000), "image/png", 422, "A imagem pode ter no máximo 8000 pixels de lado."),
        (b"", "image/png", 422, "O arquivo está vazio."),
    ],
)
async def test_rejects_what_is_not_a_valid_image(
    client: AsyncClient, admin: str, data: bytes, content_type: str, status: int, message: str
) -> None:
    response = await upload(client, admin, data, content_type)
    assert response.status_code == status, response.text
    assert response.json()["error"]["message"] == message


async def test_size_limit(client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch) -> None:
    big = png() + b"\x00" * (content_module.MAX_BYTES + 1)
    response = await upload(client, admin, big)
    assert (response.status_code, response.json()["error"]["code"]) == (413, "image_too_large")


async def test_archive_and_other_organizations(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, admin: str
) -> None:
    image = (await upload(client, admin, png())).json()
    other = Organization(name="Concorrente", slug="concorrente-imagens")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    assert (
        await client.get(f"{URL}/{image['id']}/content", headers=auth_header(outsider))
    ).status_code == 404
    assert (
        await client.delete(f"{URL}/{image['id']}", headers=auth_header(outsider))
    ).status_code == 404

    assert (
        await client.delete(f"{URL}/{image['id']}", headers=auth_header(admin))
    ).status_code == 204
    assert (await client.get(URL, headers=auth_header(admin))).json() == []
    # Relatórios que já usam a imagem continuam mostrando.
    assert (
        await client.get(f"{URL}/{image['id']}/content", headers=auth_header(admin))
    ).status_code == 200
    # Enviada de novo depois de removida: volta como uma imagem nova.
    again = await upload(client, admin, png())
    assert again.status_code == 201 and again.json()["id"] != image["id"]


async def test_watermark_in_report_and_pdf(
    client: AsyncClient, admin: str, hr_demo: dict[str, Any]
) -> None:
    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    image = (await upload(client, admin, png(40, 20))).json()
    document = example(source)
    document["page"]["watermark"] = {"image_id": image["id"], "opacity_pct": 12, "width_pct": 50}

    preview = await client.post(
        "/api/v1/reports/preview", json={"definition": document}, headers=auth_header(admin)
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["page"]["watermark"] == {
        "image_id": image["id"],
        "opacity_pct": 12,
        "width_pct": 50,
    }

    # No PDF, a imagem vai em todas as páginas.
    report = (await create(client, admin, document, name="Com marca d’água")).json()
    pdf = await client.post(
        f"/api/v1/reports/{report['id']}/export/pdf", json={}, headers=auth_header(admin)
    )
    assert pdf.status_code == 200, pdf.text
    pages = PdfReader(io.BytesIO(pdf.content)).pages
    assert len(pages) >= 2
    assert all(page.images for page in pages)

    document["page"]["watermark"]["image_id"] = str(uuid.uuid4())
    checked = (
        await client.post("/api/v1/reports/validate", json=document, headers=auth_header(admin))
    ).json()
    assert checked["errors"] == [
        {
            "path": "page.watermark.image_id",
            "message": "A imagem não existe na biblioteca da organização.",
        }
    ]
    document["page"]["watermark"]["opacity_pct"] = 90
    response = await client.post(
        "/api/v1/reports/validate", json=document, headers=auth_header(admin)
    )
    assert response.status_code == 422 or response.json()["valid"] is False


async def test_image_block_in_report(
    client: AsyncClient, admin: str, hr_demo: dict[str, Any]
) -> None:
    source = await create_source(client, admin, hr_demo)
    await discover(client, admin, source, ["hr"])
    image = (await upload(client, admin, png())).json()
    document = example(source)
    document["layout"]["header"].insert(
        0,
        {
            "type": "image",
            "image_id": image["id"],
            "width_pct": 20,
            "align": "right",
            "alt": "Logo",
        },
    )

    preview = await client.post(
        "/api/v1/reports/preview", json={"definition": document}, headers=auth_header(admin)
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["header"][0] == {
        "type": "image",
        "image_id": image["id"],
        "width_pct": 20,
        "align": "right",
        "alt": "Logo",
    }

    await client.delete(f"{URL}/{image['id']}", headers=auth_header(admin))
    checked = (
        await client.post("/api/v1/reports/validate", json=document, headers=auth_header(admin))
    ).json()
    assert checked["errors"] == []
    assert checked["warnings"][0]["message"].startswith("A imagem foi removida da biblioteca")

    document["layout"]["header"][0]["image_id"] = str(uuid.uuid4())
    checked = (
        await client.post("/api/v1/reports/validate", json=document, headers=auth_header(admin))
    ).json()
    assert checked["errors"] == [
        {
            "path": "layout.header[0].image_id",
            "message": "A imagem não existe na biblioteca da organização.",
        }
    ]
