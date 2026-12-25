"""Exportação: o relatório salvo em PDF (texto e páginas) e em Excel (abas e células)."""

import io
from datetime import datetime, time
from typing import Any

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.reports import service as report_service
from app.reports.excel import sheet_name, typed
from app.reports.rendered import Cell
from tests.conftest import UserFactory, auth_header, login
from tests.test_report_definition import example
from tests.test_saved_reports import URL, admin, create, source_id  # noqa: F401  (fixtures)


def pages_text(pdf: bytes) -> list[str]:
    return [page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages]


async def test_pdf(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    document = example(source_id)
    # Texto vindo de quem monta o relatório sai como texto (nunca como HTML).
    document["layout"]["header"][0]["content"][0]["text"] = "Ativos <b>por</b> depto & cia"
    report = (await create(client, admin, document, name="Relação de colaboradores")).json()

    response = await client.post(
        f"{URL}/{report['id']}/export/pdf", json={"values": {}}, headers=auth_header(admin)
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == (
        'attachment; filename="001 Relacao de colaboradores.pdf"; '
        "filename*=UTF-8''001%20Rela%C3%A7%C3%A3o%20de%20colaboradores.pdf"
    )

    pages = pages_text(response.content)
    total = len(pages)
    assert total >= 2
    for number, text in enumerate(pages, start=1):
        # Cabeçalho e rodapé em todas as páginas, com “Página X de Y”.
        assert "Ativos <b>por</b> depto & cia" in text
        assert f"Página {number} de {total}" in text
        # Os títulos das colunas se repetem em cada página da tabela.
        assert "Matrícula" in text
        # Quem gerou e quando, no pé de toda página.
        assert "Gerado por Ana Admin em " in text
    assert "Total geral" in pages[-1]
    assert any("Subtotal de" in page for page in pages)

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "report.exported"))
    assert event is not None
    assert event.details["format"] == "pdf"
    assert event.details["name"] == "Relação de colaboradores"

    # O Visualizador também baixa (e continua sem editar).
    viewer = await login(client, (await make_user(role="viewer", full_name="Vera Leitora")).email)
    allowed = await client.post(
        f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(viewer)
    )
    assert allowed.status_code == 200, allowed.text
    assert "Gerado por Vera Leitora em " in pages_text(allowed.content)[0]
    denied = await client.patch(
        f"{URL}/{report['id']}", json={"name": "Outro"}, headers=auth_header(viewer)
    )
    assert denied.status_code == 403


async def test_pdf_with_page_breaks_and_records(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    document: dict[str, Any] = example(source_id)
    dataset = document["data"]["datasets"][0]
    dataset.update(group_by=[], aggregates=[], limit=3)
    document["layout"]["header"] = []
    document["layout"]["footer"] = [{"type": "page_number", "align": "center"}]
    document["layout"]["body"] = [
        {"type": "heading", "level": 1, "content": [{"type": "text", "text": "Capa"}]},
        {"type": "page_break"},
        {
            "type": "record_section",
            "dataset": "colaboradores",
            "page_break_between": True,
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Ficha de "},
                        {"type": "field", "dataset": "colaboradores", "key": "nome"},
                    ],
                }
            ],
        },
    ]
    report = (await create(client, admin, document, name="Fichas")).json()
    response = await client.post(
        f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(admin)
    )
    assert response.status_code == 200, response.text
    pages = pages_text(response.content)
    # Capa + uma ficha por página (3 registros).
    assert len(pages) == 4
    assert "Capa" in pages[0]
    assert all("Ficha de" in page for page in pages[1:])
    assert "Página 4 de 4" in pages[3]


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def values(sheet: Worksheet) -> list[list[Any]]:
    return [list(row) for row in sheet.iter_rows(values_only=True)]


async def test_excel(
    client: AsyncClient,
    session: AsyncSession,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    document = example(source_id)
    table = document["layout"]["body"][1]
    # Título que parece fórmula: vai como texto puro, o Excel nunca calcula.
    table["columns"][1]["title"] = '=HYPERLINK("http://x","Nome")'
    report = (await create(client, admin, document, name="Relação de colaboradores")).json()
    answers = {"values": {"admitidos_desde": "2000-01-01"}}
    run = (
        await client.post(f"{URL}/{report['id']}/run", json=answers, headers=auth_header(admin))
    ).json()
    total = run["body"][1]["total"]

    response = await client.post(
        f"{URL}/{report['id']}/export/excel", json=answers, headers=auth_header(admin)
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XLSX
    assert response.headers["content-disposition"].startswith(
        'attachment; filename="001 Relacao de colaboradores.xlsx"'
    )
    assert "x-export-truncated" not in response.headers
    book = load_workbook(io.BytesIO(response.content))
    # Uma aba: nomes das colunas na linha 1, um registro por linha, o subtotal de cada
    # departamento logo depois dele e o total geral no fim — totais como fórmulas do Excel.
    assert book.sheetnames == ["001 Relação de colaboradores"]
    data = book.active
    assert data is not None
    rows = values(data)
    header = rows[0]
    assert len(header) == 8
    assert header[1:3] == ["Matrícula", '=HYPERLINK("http://x","Nome")']
    title = data.cell(row=1, column=3)
    assert title.data_type == "s"
    assert title.quotePrefix
    records = [row for row in rows[1:] if isinstance(row[1], int)]
    subtotals = [row for row in rows[1:] if str(row[0]).startswith("Subtotal de ")]
    assert len(records) == total and len(subtotals) == 10
    assert len(rows) == 1 + total + 10 + 1
    grand = rows[-1]
    last = len(rows) - 1  # a última linha antes do total geral
    assert grand[0] == "Total geral"
    assert grand[1] == f"=SUBTOTAL(103,B2:B{last})"  # quantidade: conta as matrículas
    assert grand[7] == f"=SUBTOTAL(109,H2:H{last})"  # folha: soma os salários
    assert str(subtotals[0][7]).startswith("=SUBTOTAL(109,H2:H")
    # Filtro só nos registros e subtotais; título e primeira coluna fixos (8 colunas).
    assert data.auto_filter.ref == f"A1:H{last}"
    assert data.freeze_panes == "B2"
    # Os “+/−” do Excel: registros um nível abaixo dos subtotais.
    assert data.row_dimensions[2].outline_level == 1
    first = rows[1]
    assert isinstance(first[0], str) and first[0]  # agrupamento (departamento) como coluna
    assert isinstance(first[5], datetime)  # admissão: data de verdade
    assert data.cell(row=2, column=6).number_format == "dd/mm/yyyy"
    assert isinstance(first[7], int | float)  # salário: número em R$
    assert "R$" in data.cell(row=2, column=8).number_format

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "report.exported"))
    assert event is not None
    assert event.outcome == "success"
    assert event.details["format"] == "excel"
    assert event.details["file"] == "001 Relação de colaboradores.xlsx"
    assert event.details["size_bytes"] == len(response.content)
    assert event.details["row_limit"] == 50_000
    assert event.details["truncated"] is False
    assert event.details["datasets"] == {"colaboradores": {"shown": total, "total": total}}
    assert event.details["answered"] == ["admitidos_desde"]
    assert isinstance(event.details["duration_ms"], int)


async def test_summary_table_exports(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    """Só os totais de cada grupo: no Excel e no PDF, uma linha por departamento."""
    document = example(source_id)
    document["layout"]["body"][1]["summary"] = True
    report = (await create(client, admin, document, name="Quadro por departamento")).json()
    excel = await client.post(
        f"{URL}/{report['id']}/export/excel", json={}, headers=auth_header(admin)
    )
    assert excel.status_code == 200, excel.text
    sheet = load_workbook(io.BytesIO(excel.content)).active
    assert sheet is not None
    rows = values(sheet)
    assert rows[0] == ["Nome do departamento", "Colaboradores", "Folha"]
    assert len(rows) == 1 + 10 + 1
    assert all(isinstance(row[1], int) and isinstance(row[2], int | float) for row in rows[1:-1])
    # Total geral: a soma da coluna de cada total.
    assert rows[-1] == ["Total geral", "=SUBTOTAL(109,B2:B11)", "=SUBTOTAL(109,C2:C11)"]
    pdf = await client.post(f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(admin))
    assert pdf.status_code == 200, pdf.text
    text = "".join(pages_text(pdf.content))
    assert "Nome do departamento" in text and "Folha" in text
    assert "Matrícula" not in text  # sem a lista de pessoas


async def test_page_per_group_and_colors_in_files(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    """Uma página por departamento no PDF; as cores das regras no PDF e no Excel."""
    document = example(source_id)
    table = document["layout"]["body"][1]
    table["columns"][6]["highlights"] = [{"operator": "greater_than", "value": 10000}]
    report = (await create(client, admin, document, name="Por departamento")).json()
    single = await client.post(
        f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(admin)
    )
    table["page_per_group"] = True
    report = (await create(client, admin, document, name="Uma página por departamento")).json()
    paged = await client.post(
        f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(admin)
    )
    assert paged.status_code == 200, paged.text
    pages = pages_text(paged.content)
    assert len(pages) > len(pages_text(single.content))  # cada departamento começa uma folha
    # Cada página começa um departamento: o título do grupo aparece em páginas diferentes.
    departments = [
        line
        for page in pages
        for line in page.splitlines()
        if line.startswith("Nome do departamento:")
    ]
    assert len(departments) == 10
    assert (
        len(
            {page_index for page_index, page in enumerate(pages) if "Nome do departamento:" in page}
        )
        == 10
    )

    # No Excel: uma aba por departamento, com o total dele; a cor como formatação condicional
    # do próprio Excel (continua valendo se mudarem os números).
    excel = await client.post(
        f"{URL}/{report['id']}/export/excel", json={}, headers=auth_header(admin)
    )
    book = load_workbook(io.BytesIO(excel.content))
    assert len(book.sheetnames) == 10
    sheet = book.worksheets[0]
    rows = values(sheet)
    assert rows[0][0] == "Matrícula"  # o departamento é a aba: não vira coluna
    assert rows[-1][0] == f"=SUBTOTAL(103,A2:A{len(rows) - 1})"
    assert rows[-1][1] == "Total"  # o rótulo vai na primeira coluna sem fórmula
    rules = [
        rule
        for formatting in sheet.conditional_formatting
        for rule in formatting.rules
        if rule.type == "cellIs"
    ]
    assert [(rule.operator, rule.formula) for rule in rules] == [("greaterThan", ["10000"])]
    assert rules[0].dxf.font.color.rgb == "FFB91C1C"
    plain: Any = sheet.cell(row=2, column=7).font.color
    assert plain is None or plain.rgb != "FFB91C1C"  # a cor não vai pintada à mão


async def test_failed_export_is_audited(
    client: AsyncClient,
    session: AsyncSession,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    report = (await create(client, admin, example(source_id))).json()
    response = await client.post(
        f"{URL}/{report['id']}/export/pdf",
        json={"values": {"admitidos_desde": "ontem"}},
        headers=auth_header(admin),
    )
    assert response.status_code == 422
    event = await session.scalar(
        select(AuditLog).where(
            AuditLog.action == "report.exported", AuditLog.resource_id == report["id"]
        )
    )
    assert event is not None
    assert event.outcome == "failure"
    assert event.details == {
        "format": "pdf",
        "reason": "invalid_parameters",
        "answered": ["admitidos_desde"],
    }


async def test_excel_records_and_limit(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document: dict[str, Any] = example(source_id)
    document["data"]["datasets"][0].update(group_by=[], aggregates=[])
    field = {"type": "field", "dataset": "colaboradores"}
    document["layout"]["body"] = [
        {
            "type": "record_section",
            "dataset": "colaboradores",
            "content": [
                {"type": "heading", "level": 2, "content": [{**field, "key": "nome"}]},
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Admitido em "},
                        {**field, "key": "admissao"},
                        {"type": "text", "text": " — "},
                        {**field, "key": "nome"},
                    ],
                },
            ],
        },
    ]
    report = (await create(client, admin, document, name="Fichas")).json()
    monkeypatch.setitem(report_service.EXPORT_MAX_ROWS, "excel", 3)
    response = await client.post(
        f"{URL}/{report['id']}/export/excel", json={}, headers=auth_header(admin)
    )
    assert response.status_code == 200, response.text
    # Cortou no limite: a tela avisa (vieram 3 de N).
    shown, existing = response.headers["x-export-truncated"].split("/")
    assert shown == "3" and int(existing) > 3
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["001 Fichas"]
    assert book.active is not None
    rows = values(book.active)
    # Sem tabela: os campos da ficha viram as colunas (sem repetir).
    assert rows[0] == ["Nome completo", "Data de admissão"]
    assert len(rows) == 4
    assert all(isinstance(row[0], str) and isinstance(row[1], datetime) for row in rows[1:])


async def test_excel_needs_a_table_or_records(
    client: AsyncClient,
    session: AsyncSession,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    document: dict[str, Any] = example(source_id)
    document["layout"]["body"] = document["layout"]["body"][:1]  # só o parágrafo
    report = (await create(client, admin, document, name="Só texto")).json()
    response = await client.post(
        f"{URL}/{report['id']}/export/excel", json={}, headers=auth_header(admin)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "nothing_to_export"
    # O PDF continua possível.
    pdf = await client.post(f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(admin))
    assert pdf.status_code == 200


def test_typed_values() -> None:
    assert typed(Cell(text="15,3%", value="15.3"), "percent") == pytest.approx(0.153)
    assert typed(Cell(text="R$ 1.234,50", value="1234.50"), "currency_brl") == 1234.5
    assert typed(Cell(text="10234", value=10234), "plain") == 10234
    # Número grande demais para o Excel guardar exato: vai como texto.
    assert typed(Cell(text="1234567890123456", value=1234567890123456), "plain") == (
        "1234567890123456"
    )
    assert typed(Cell(text="01/02/2025", value="2025-02-01"), "date") == datetime(2025, 2, 1)
    assert typed(Cell(text="08:30", value="08:30:00"), "time") == time(8, 30)
    # CPF com zero à esquerda continua texto.
    assert typed(Cell(text="012.345.678-90", value="01234567890"), "cpf") == "012.345.678-90"
    assert typed(Cell(text="Sim", value=True), "yes_no") == "Sim"
    assert typed(Cell(text="", value=None), "decimal") is None
    assert typed(Cell(text="abc", value="abc"), "decimal") == "abc"
    assert sheet_name("001 Férias: 2025/2026 [RH]?") == "001 Férias 2025 2026 RH"
    assert sheet_name("x" * 40) == "x" * 31


async def test_chart_in_pdf_and_excel(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
) -> None:
    """O gráfico vai no PDF (como imagem) e no Excel (aba com os valores e o gráfico do Excel)."""
    document = example(source_id)
    document["layout"]["body"][1]["summary"] = True
    document["layout"]["body"].append(
        {
            "type": "chart",
            "dataset": "colaboradores",
            "kind": "column",
            "value": "quantidade",
            "title": "Por departamento",
        }
    )
    report = (await create(client, admin, document, name="Gráfico por departamento")).json()
    pdf = await client.post(f"{URL}/{report['id']}/export/pdf", json={}, headers=auth_header(admin))
    assert pdf.status_code == 200, pdf.text
    reader = PdfReader(io.BytesIO(pdf.content))
    assert any(page.images for page in reader.pages) or "Por departamento" in "".join(
        pages_text(pdf.content)
    )
    excel = await client.post(
        f"{URL}/{report['id']}/export/excel", json={}, headers=auth_header(admin)
    )
    assert excel.status_code == 200, excel.text
    book = load_workbook(io.BytesIO(excel.content))
    assert book.sheetnames[1] == "Gráfico 1 Por departamento"
    sheet = book[book.sheetnames[1]]
    rows = values(sheet)
    assert rows[0] == ["Nome do departamento", "Colaboradores"]
    assert len(rows) - 1 == 10 and sum(row[1] for row in rows[1:]) == 501
    assert len(sheet._charts) == 1  # type: ignore[attr-defined]
