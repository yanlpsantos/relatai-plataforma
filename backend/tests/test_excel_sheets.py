"""Excel: várias abas (uma por tabela), barras de dados, linhas alternadas e cores condicionais."""

import io
from typing import Any

from openpyxl import load_workbook

from app.reports.excel import render_excel
from app.reports.rendered import RenderedReport


def table(title: str, rows: list[tuple[str, float]], **extra: Any) -> dict[str, Any]:
    return {
        "type": "data_table",
        "dataset": "d",
        "style": {"lines": "rows", "striped": False, "compact": False},
        "columns": [
            {"key": "nome", "title": title, "align": "left", "width_pct": None, "format": "text"},
            {
                "key": "salario",
                "title": "Salário",
                "align": "right",
                "width_pct": None,
                "format": "currency_brl",
            },
        ],
        "items": [
            {
                "type": "row",
                "cells": [{"text": n, "value": n}, {"text": f"R$ {v}", "value": str(v)}],
            }
            for n, v in rows
        ],
        "totals": [],
        "empty_message": None,
        "shown": len(rows),
        "total": len(rows),
        "truncated": False,
        "notice": None,
        **extra,
    }


def heading(text: str) -> dict[str, Any]:
    return {"type": "heading", "level": 2, "align": "left", "content": [{"text": text}]}


def book(body: list[dict[str, Any]]) -> Any:
    report = RenderedReport.model_validate(
        {
            "generated_at": "2026-10-09T10:00:00-03:00",
            "page": {"size": "A4", "orientation": "portrait", "margins_mm": (20, 15, 20, 15)},
            "parameters": [],
            "header": [],
            "body": body,
            "footer": [],
        }
    )
    return load_workbook(io.BytesIO(render_excel(report, "001 Folha")))


def test_uma_aba_por_tabela_com_o_titulo_de_cima() -> None:
    rows = [("Ana", 3000.0), ("Bia", 5000.0)]
    workbook = book(
        [
            heading("Ignorado: é a primeira"),
            table("Nome", rows),
            heading("Gerentes"),
            table("Nome", rows),
            table("Departamento", rows, summary=True),
            table("Nome", rows),
        ]
    )
    assert workbook.sheetnames == ["001 Folha", "Gerentes", "Resumo", "Tabela 4"]


def test_barras_linhas_alternadas_e_cor_por_regra() -> None:
    rows = [("Ana", 3000.0), ("Bia", 12000.0), ("Caio", 7000.0)]
    data = table("Nome", rows, style={"lines": "rows", "striped": True, "compact": False})
    data["columns"][1]["data_bar"] = True
    data["columns"][0]["highlights"] = [{"operator": "equals", "value": "Bia", "tone": "blue"}]
    sheet = book([data]).worksheets[0]
    kinds = {
        (str(formatting.sqref), rule.type)
        for formatting in sheet.conditional_formatting
        for rule in formatting.rules
    }
    assert ("B2:B4", "dataBar") in kinds  # barra na coluna do salário
    assert ("A2:B4", "expression") in kinds  # linhas alternadas
    assert ("A2:A4", "cellIs") in kinds  # “Bia” em azul
    assert sheet["A1"].font.bold and sheet["A1"].fill.fgColor.rgb == "FFF1F5F9"  # títulos
    assert sheet.freeze_panes == "A2"  # duas colunas: só a linha dos títulos fica fixa
