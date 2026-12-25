"""Copilot: matriz (tabela dinâmica), aba de resumo e barras de dados."""

import pytest

from app.copilot.operations import OperationError
from app.reports.definition import ReportDefinition
from tests.test_copilot_operations import DEPT, add, blank, root_field, run, table


def test_matriz_departamentos_por_situacao_com_variacao() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        ("set_pivot", {"columns": {"field": root_field("status")}, "change": True}),
    )
    dataset = doc["data"]["datasets"][0]
    assert dataset["group_by"][-1] == "situacao"  # as colunas: o último agrupamento
    main = table(doc)
    assert main["summary"] and main["pivot"] and main["pivot_change"]
    assert main["pivot_value"] == main["group_subtotals"][0]  # a quantidade, que entrou sozinha
    assert summaries[-1].startswith("Incluir o total “Quantidade” em cada grupo; ")
    assert "matriz com Nome do departamento nas linhas, Situação nas colunas" in summaries[-1]
    assert "variação em %" in summaries[-1]
    ReportDefinition.model_validate(doc)

    undone, _ = run(doc, ("set_pivot", {"on": False}))
    assert "pivot" not in table(undone) and table(undone)["summary"]


def test_matriz_precisa_das_linhas() -> None:
    with pytest.raises(OperationError, match="agrupe antes"):
        run(blank(), ("set_pivot", {"columns": {"field": root_field("status")}}))


def test_aba_de_resumo_depois_da_lista() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        ("add_total", {"function": "sum", "of": root_field("salary"), "where": "both"}),
        ("add_summary_table", {"title": "Por departamento"}),
    )
    body = doc["layout"]["body"]
    assert [block["type"] for block in body] == ["heading", "data_table", "heading", "data_table"]
    assert body[2]["content"][0]["text"] == "Por departamento"
    summary = body[3]
    assert summary["summary"] and summary["group_subtotals"] == table(doc)["group_subtotals"]
    assert summaries[-1] == "Aba “Por departamento”: só os totais de cada grupo, depois da lista"
    with pytest.raises(OperationError, match="já tem a tabela de resumo"):
        run(doc, ("add_summary_table", {}))


def test_barras_de_dados() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        add(root_field("salary")),
        ("set_data_bars", {"columns": [{"key": "salario"}]}),
    )
    assert table(doc)["bars"] == ["salario"]
    assert summaries[-1] == "Tabela: barras de dados em “Salário”"
    with pytest.raises(OperationError, match="só para números"):
        run(doc, ("set_data_bars", {"columns": [{"key": "nome_completo"}]}))
    cleared, _ = run(doc, ("set_data_bars", {"columns": []}))
    assert "bars" not in table(cleared)
