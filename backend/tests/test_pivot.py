"""Matriz (tabela cruzada) e comparação de colunas, com o banco fictício de RH."""

import io
from typing import Any

from httpx import AsyncClient
from openpyxl import load_workbook

from tests.conftest import auth_header
from tests.test_report_lookup import source_id, token  # noqa: F401  (fixtures)
from tests.test_saved_reports import create

URL = "/api/v1/reports"


def root(column: str) -> dict[str, str]:
    return {"table": "root", "column": column}


def matrix(source: str, rows: str, across: dict[str, Any], **table: Any) -> dict[str, Any]:
    """Colaboradores: `rows` nas linhas, `across` (campo ou cálculo) nas colunas, a quantidade
    em cada cruzamento."""
    fields = [{"key": rows, "ref": root(rows)}]
    calculated = []
    if "expr" in across:
        calculated.append(across)
    else:
        fields.append(across)
    return {
        "schema_version": 1,
        "data": {
            "datasets": [
                {
                    "key": "dados",
                    "source_id": source,
                    "root": {"schema": "hr", "table": "employees"},
                    "fields": fields,
                    "calculated": calculated,
                    "filter": table.pop("filter", None),
                    "sort": [{"key": rows}],
                    "group_by": [rows, across["key"]],
                    "aggregates": [{"key": "qtd", "fn": "count", "label": "Pessoas"}],
                }
            ]
        },
        "layout": {
            "body": [
                {
                    "type": "data_table",
                    "dataset": "dados",
                    "summary": True,
                    "pivot": True,
                    "group_subtotals": ["qtd"],
                    "totals": ["qtd"],
                    **table,
                }
            ]
        },
    }


def grid(report: dict[str, Any]) -> list[list[str]]:
    table = report["body"][0]
    return [[column["title"] for column in table["columns"]]] + [
        [cell["text"] for cell in item["cells"]] for item in table["items"]
    ]


async def preview(client: AsyncClient, token: str, document: dict[str, Any]) -> Any:  # noqa: F811
    response = await client.post(
        f"{URL}/preview", json={"definition": document}, headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_situacao_por_sexo(client: AsyncClient, token: str, source_id: str) -> None:  # noqa: F811
    document = matrix(source_id, "status", {"key": "sexo", "ref": root("gender")})
    report = await preview(client, token, document)
    assert grid(report) == [
        ["status", "F", "M", "Total"],
        ["ACTIVE", "260", "241", "501"],
        ["ON_LEAVE", "11", "16", "27"],
        ["TERMINATED", "47", "25", "72"],
        ["Total", "318", "282", "600"],
    ]
    assert report["body"][0]["items"][-1]["total"] is True

    # No Excel: a mesma grade (a linha “Total” em negrito).
    saved = (await create(client, token, document, name="Situação por sexo")).json()
    excel = await client.post(
        f"{URL}/{saved['id']}/export/excel", json={}, headers=auth_header(token)
    )
    sheet = load_workbook(io.BytesIO(excel.content)).worksheets[0]
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    assert rows[0] == ["status", "F", "M", "Total"]
    assert rows[-1] == ["Total", 318, 282, 600]
    assert sheet.cell(row=len(rows), column=2).font.bold


async def test_mes_a_mes_com_variacao(client: AsyncClient, token: str, source_id: str) -> None:  # noqa: F811
    month = {
        "key": "mes",
        "label": "Mês",
        "expr": {
            "fn": "format_date",
            "args": [{"field": root("admission_date")}, {"value": "aaaa-mm"}],
        },
    }
    period = {
        "type": "group",
        "op": "and",
        "items": [
            {
                "type": "condition",
                "field": root("admission_date"),
                "operator": "between",
                "value": ["2025-01-01", "2025-02-28"],
            }
        ],
    }
    document = matrix(source_id, "status", month, filter=period, pivot_change=True)
    report = await preview(client, token, document)
    rows = grid(report)
    assert rows[0] == ["status", "2025-01", "2025-02", "Var. %", "Total"]
    assert rows[-1] == ["Total", "4", "3", "-25%", "7"]
