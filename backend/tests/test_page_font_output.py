"""Tamanho da letra (como no Word) e formato do relatório (folha A4 ou planilha do Excel)."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.reports.definition import PageSettings, ReportDefinition
from app.reports.diff import summarize
from app.reports.pdf import _html, _number_tables
from tests.test_copilot_operations import add, blank, root_field, run
from tests.test_pdf_fit import report


def test_padrao_e_limites() -> None:
    page = PageSettings()
    assert (page.output, page.font_size) == ("a4", 9)
    assert PageSettings(font_size=11, output="excel").font_size == 11
    for wrong in ({"font_size": 3}, {"font_size": 40}, {"output": "pdf"}):
        with pytest.raises(ValidationError):
            PageSettings.model_validate(wrong)


def html(font_size: int) -> str:
    data: dict[str, Any] = report(3).model_dump(mode="json")
    data["page"]["font_size"] = font_size
    _number_tables(data, [])
    margin = {"top": 15, "right": 15, "bottom": 15, "left": 15}
    return _html(data, title="t", images={}, margin=margin, stamp="Gerado")


def test_pdf_acompanha_o_tamanho_da_letra() -> None:
    assert "font-size: 8.50pt" in html(9)  # padrão: como antes
    bigger = html(11)
    assert "font-size: 10.39pt" in bigger  # tabela: 8,5 × 11/9
    assert "font-size: 18.33pt" in bigger  # título nível 1: 15 × 11/9


def test_copilot_muda_a_letra() -> None:
    doc, summaries = run(blank(), add(root_field("full_name")), ("set_page", {"font_size": 11}))
    assert doc["page"]["font_size"] == 11
    assert summaries[-1] == "Letra tamanho 11"


def test_historico_mostra_letra_e_formato() -> None:
    before = ReportDefinition.model_validate(blank()).model_dump(mode="json")
    after = ReportDefinition.model_validate(blank()).model_dump(mode="json")
    after["page"].update(font_size=12, output="excel")
    texts = [change.message for change in summarize(before, after)]
    assert "Letra tamanho 12" in texts
    assert "Formato: planilha do Excel" in texts
