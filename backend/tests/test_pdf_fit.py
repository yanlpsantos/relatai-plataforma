"""PDF: tabela mais larga que a página encolhe (letra e espaços) até caber na margem."""

from typing import Any

from weasyprint import HTML  # type: ignore[import-untyped]

from app.reports.pdf import MIN_TABLE_SCALE, _html, _number_tables, _overflows, embedded_only
from app.reports.rendered import RenderedReport

TITLES = [
    "Matrícula",
    "Nome completo",
    "CPF (somente dígitos)",
    "Data de nascimento",
    "Sexo (F/M)",
    "E-mail corporativo",
    "Data de admissão",
    "Data de desligamento",
    "Situação",
    "Salário mensal",
]
ROW = [
    "1171",
    "Aline Campos Freitas",
    "77901185025",
    "30/05/1981",
    "F",
    "aline.campos550@boreal-logistica.example",
    "22/12/2022",
    "25/07/2025",
    "TERMINATED",
    "R$ 3.179,13",
]


def report(columns: int) -> RenderedReport:
    def column(index: int) -> dict[str, Any]:
        align = "right" if index in (0, 9) else "left"
        return {"key": f"c{index}", "title": TITLES[index], "align": align, "width_pct": None}

    table = {
        "type": "data_table",
        "dataset": "dados",
        "style": {"lines": "rows", "striped": False, "compact": False},
        "columns": [column(i) for i in range(columns)],
        "items": [
            {"type": "row", "cells": [{"text": ROW[i], "value": ROW[i]} for i in range(columns)]}
        ]
        * 20,
        "totals": [],
        "empty_message": None,
        "shown": 20,
        "total": 20,
        "truncated": False,
        "notice": None,
    }
    return RenderedReport.model_validate(
        {
            "generated_at": "2026-10-09T10:00:00-03:00",
            "page": {"size": "A4", "orientation": "portrait", "margins_mm": (15, 15, 15, 15)},
            "parameters": [],
            "header": [],
            "body": [table],
            "footer": [],
        }
    )


def layout(data: dict[str, Any]) -> Any:
    margin = {"top": 15, "right": 15, "bottom": 15, "left": 15}
    html = _html(data, title="t", images={}, margin=margin, stamp="Gerado")
    return HTML(string=html, url_fetcher=embedded_only()).render()


def test_tabela_larga_encolhe_ate_caber() -> None:
    data = report(10).model_dump(mode="json")
    tables = _number_tables(data, [])
    wide = _overflows(layout(data))
    assert set(wide) == {0} and wide[0] < 1  # 10 colunas não cabem em pé
    tables[0]["fit_scale"] = max(MIN_TABLE_SCALE, int(wide[0] * 0.99 * 1000) / 1000)
    assert _overflows(layout(data)) == {}


def test_tabela_que_cabe_fica_como_esta() -> None:
    data = report(4).model_dump(mode="json")
    _number_tables(data, [])
    assert _overflows(layout(data)) == {}


def test_barra_de_dados_no_pdf() -> None:
    data = report(3).model_dump(mode="json")
    data["body"][0]["columns"][0]["data_bar"] = True
    _number_tables(data, [])
    html = _html(
        data,
        title="t",
        images={},
        margin={"top": 15, "right": 15, "bottom": 15, "left": 15},
        stamp="Gerado",
    )
    # Todas as linhas têm o mesmo valor: a barra cheia em cada uma.
    assert html.count("linear-gradient(to right, rgba(147, 197, 253, 0.55) 100.0%") == 20
