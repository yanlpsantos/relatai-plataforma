"""As operações do Copilot — formato, aplicação pura, resumos e validação final."""

import json
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import CatalogColumn
from app.copilot.apply import apply_operations, fit_widths, make_key, number_document
from app.copilot.catalog_view import (
    CatalogView,
    ColumnInfo,
    LinkInfo,
    TableInfo,
    load_catalog_view,
)
from app.copilot.formula import FormulaError, explain, parse_formula
from app.copilot.logos import CompanyLogos, Logo
from app.copilot.operations import OperationError, parse_operation, tool_specs
from app.copilot.provider import ToolCall
from app.copilot.validator import check_proposal, parse_calls
from app.organizations.models import Organization
from tests.test_report_definition import admin_token, source_id  # noqa: F401  (fixtures)

EMP = ("hr", "employees")
DEP = ("hr", "departments")


def col(name: str, label: str, kind: str = "text") -> ColumnInfo:
    return ColumnInfo(name=name, label=label, logical_type=kind)


CATALOG = CatalogView(
    tables={
        EMP: TableInfo(
            schema="hr",
            name="employees",
            label="Colaboradores",
            columns={
                c.name: c
                for c in [
                    col("full_name", "Nome completo"),
                    col("status", "Situação"),
                    col("admission_date", "Data de admissão", "date"),
                    col("salary", "Salário", "decimal"),
                    col("registration_number", "Matrícula", "integer"),
                ]
            },
        ),
        DEP: TableInfo(
            schema="hr",
            name="departments",
            label="Departamentos",
            columns={"name": col("name", "Nome do departamento")},
        ),
    },
    links=[
        LinkInfo(source=EMP, via=("department_id",), target=DEP, name="Departamento"),
        LinkInfo(source=EMP, via=("manager_id",), target=EMP, name="Gestor"),
    ],
)
DEPT = {"links": [{"via": ["department_id"], "table": "hr.departments"}], "column": "name"}
MANAGER = {"links": [{"via": ["manager_id"], "table": "hr.employees"}], "column": "full_name"}


def blank(source: str = "00000000-0000-0000-0000-000000000001") -> dict[str, Any]:
    """Como o editor cria um relatório novo (título + tabela vazia)."""
    return {
        "schema_version": 1,
        "page": {"size": "A4", "orientation": "portrait", "margins_mm": [20, 15, 20, 15]},
        "data": {
            "datasets": [
                {
                    "key": "dados",
                    "source_id": source,
                    "root": {"schema": "hr", "table": "employees"},
                    "joins": [],
                    "fields": [],
                }
            ],
            "parameters": [],
        },
        "layout": {
            "header": [],
            "body": [
                {"type": "heading", "level": 1, "content": [{"type": "text", "text": "Novo"}]},
                {"type": "data_table", "dataset": "dados", "columns": []},
            ],
            "footer": [],
        },
    }


def run(
    doc: dict[str, Any], *calls: tuple[str, dict[str, Any]]
) -> tuple[dict[str, Any], list[str]]:
    operations = [parse_operation(name, args) for name, args in calls]
    return apply_operations(doc, operations, CATALOG)


def add(field: dict[str, Any], **extra: Any) -> tuple[str, dict[str, Any]]:
    return ("add_column", {"field": field, **extra})


def root_field(column: str) -> dict[str, Any]:
    return {"column": column}


def dataset(doc: dict[str, Any]) -> dict[str, Any]:
    value: dict[str, Any] = doc["data"]["datasets"][0]
    return value


def table(doc: dict[str, Any]) -> dict[str, Any]:
    value: dict[str, Any] = doc["layout"]["body"][1]
    return value


def test_chaves_e_larguras_como_o_editor() -> None:
    assert make_key("Nome do departamento", []) == "nome_do_departamento"
    assert make_key("Salário", ["salario"]) == "salario_2"
    assert make_key("123", []) == "c_123"
    assert make_key("root", []) == "root_1"
    assert fit_widths([30, 30, 30]) == [34, 33, 33]
    assert sum(fit_widths([10, 80, 5, 5])) == 100


def test_colunas_campos_e_juncoes() -> None:
    original = blank()
    doc, summaries = run(
        original,
        add(root_field("full_name")),
        add(DEPT),
        add(MANAGER),
        add(root_field("salary"), title="Salário bruto", position=1),
    )
    assert original == blank()  # o documento recebido fica intacto
    assert dataset(doc)["joins"] == [
        {
            "key": "departamento",
            "source": "root",
            "via": ["department_id"],
            "table": {"schema": "hr", "table": "departments"},
        },
        {
            "key": "gestor",
            "source": "root",
            "via": ["manager_id"],
            "table": {"schema": "hr", "table": "employees"},
        },
    ]
    assert [f["key"] for f in dataset(doc)["fields"]] == [
        "nome_completo",
        "departamento_nome_do_departamento",
        "gestor_nome_completo",
        "salario",
    ]
    # O nome repetido ganha o caminho no título; o título próprio vale; a posição também.
    assert table(doc)["columns"] == [
        {"key": "salario", "title": "Salário bruto"},
        {"key": "nome_completo"},
        {"key": "departamento_nome_do_departamento"},
        {"key": "gestor_nome_completo", "title": "Nome completo (Gestor)"},
    ]
    assert summaries == [
        "Incluir a coluna “Nome completo”",
        "Incluir a coluna “Nome do departamento”",
        "Incluir a coluna “Nome completo (Gestor)”",
        "Incluir a coluna “Salário bruto”",
    ]

    # Mover, renomear, formatar, retirar (o campo e a junção que sobraram saem).
    doc, summaries = run(
        doc,
        ("move_column", {"key": "salario", "position": 4}),
        ("rename_column", {"key": "salario", "title": ""}),
        ("set_column_format", {"key": "salario", "format": "currency_brl"}),
        ("remove_column", {"key": "gestor_nome_completo"}),
    )
    assert [c["key"] for c in table(doc)["columns"]] == [
        "nome_completo",
        "departamento_nome_do_departamento",
        "salario",
    ]
    assert table(doc)["columns"][2] == {"key": "salario", "format": "currency_brl"}
    assert [j["key"] for j in dataset(doc)["joins"]] == ["departamento"]
    assert "gestor_nome_completo" not in [f["key"] for f in dataset(doc)["fields"]]
    assert summaries == [
        "Mover a coluna “Salário bruto” para a posição 4",
        "Voltar o título da coluna “Salário bruto” ao nome do campo",
        "Mostrar a coluna “Salário” como moeda (R$ 1.234,56)",
        "Retirar a coluna “Nome completo (Gestor)”",
    ]


def test_larguras_se_ajustam_quando_a_tabela_tem_larguras() -> None:
    doc, _ = run(blank(), add(root_field("full_name")), add(root_field("status")))
    for column, width in zip(table(doc)["columns"], (70, 30), strict=True):
        column["width_pct"] = width
    doc, _ = run(doc, add(root_field("salary")))
    widths = [c["width_pct"] for c in table(doc)["columns"]]
    assert sum(widths) == 100 and len(widths) == 3


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (add({"column": "cpf"}), "O campo “cpf” não existe em Colaboradores"),
        (
            add({"links": [{"via": ["position_id"], "table": "hr.departments"}], "column": "name"}),
            "Não há ligação de Colaboradores para Departamentos pelo(s) campo(s) position_id. "
            "Ligações de Colaboradores: department_id → hr.departments; manager_id → hr.employees.",
        ),
        (
            add({"links": [{"via": ["x"], "table": "hr.nada"}], "column": "name"}),
            "A tabela “hr.nada”",
        ),
        (("remove_column", {"key": "nada"}), "“nada” não é coluna da tabela"),
        (("set_base_table", {"table": "hr.departments"}), "a tabela base só pode ser escolhida"),
    ],
)
def test_erros_que_a_ia_entende(call: tuple[str, dict[str, Any]], message: str) -> None:
    doc, _ = run(blank(), add(root_field("full_name")))
    with pytest.raises(OperationError) as exc:
        run(doc, add(root_field("status")), call)
    assert str(exc.value).startswith("Operação 2: ")
    assert message in str(exc.value)


def test_coluna_repetida() -> None:
    doc, _ = run(blank(), add(root_field("full_name")))
    # Pedir de novo uma coluna que já está não estraga a proposta: nada muda.
    again, summaries = run(doc, add(root_field("full_name")))
    assert again == doc
    assert summaries == ["A coluna “Nome completo” já está na tabela"]


def test_tabela_base_em_relatorio_vazio() -> None:
    doc = blank()
    dataset(doc)["root"] = None
    with pytest.raises(OperationError, match="Escolha antes a tabela base"):
        run(doc, add(root_field("full_name")))
    doc, summaries = run(
        doc, ("set_base_table", {"table": "hr.employees"}), add(root_field("full_name"))
    )
    assert dataset(doc)["root"] == {"schema": "hr", "table": "employees"}
    assert summaries[0] == "Usar Colaboradores como tabela base"


def test_filtros_fixos_perguntados_e_logica() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        (
            "add_filter",
            {"field": {"field": {"column": "status"}}, "operator": "equals", "values": ["ACTIVE"]},
        ),
        (
            "add_filter",
            {"field": {"field": {"column": "admission_date"}}, "operator": "between", "ask": True},
        ),
        ("add_filter", {"field": {"field": DEPT}, "operator": "in_list", "values": ["TI", "RH"]}),
        (
            "add_filter",
            {
                "field": {"field": {"column": "salary"}},
                "operator": "greater_than",
                "values": ["3500,50"],
            },
        ),
        (
            "add_filter",
            {
                "field": {"field": {"column": "admission_date"}},
                "operator": "less_than",
                "values": ["31/12/2025"],
            },
        ),
        ("set_filter_logic", {"logic": "or"}),
    )
    items = dataset(doc)["filter"]["items"]
    assert dataset(doc)["filter"]["op"] == "or"
    assert items[0]["value"] == "ACTIVE"
    assert items[1]["param"] == ["data_de_admissao_de", "data_de_admissao_ate"]
    assert items[2] == {
        "type": "condition",
        "field": {"table": "departamento", "column": "name"},
        "operator": "in_list",
        "value": ["TI", "RH"],
    }
    assert items[3]["value"] == 3500.5
    assert items[4]["value"] == "2025-12-31"
    assert [(p["key"], p["type"], p["required"]) for p in doc["data"]["parameters"]] == [
        ("data_de_admissao_de", "date", False),
        ("data_de_admissao_ate", "date", False),
    ]
    assert summaries[1:] == [
        "Filtrar: Situação é igual a “ACTIVE”",
        "Filtrar: Data de admissão entre (perguntado ao rodar)",
        "Filtrar: Nome do departamento está na lista “TI”, “RH”",
        "Filtrar: Salário maior que 3500.5",
        "Filtrar: Data de admissão menor que 31/12/2025",
        "Filtros: basta um valer",
    ]

    # Retirar: as perguntas e as junções que sobraram saem junto.
    doc, summaries = run(doc, ("remove_filter", {"number": 2}), ("remove_filter", {"number": 2}))
    assert doc["data"]["parameters"] == []
    assert dataset(doc)["joins"] == []
    assert summaries == [
        "Retirar o filtro Data de admissão entre (perguntado ao rodar)",
        "Retirar o filtro Nome do departamento está na lista “TI”, “RH”",
    ]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            {"field": {"field": {"column": "salary"}}, "operator": "contains", "values": ["1"]},
            "não vale para o campo “Salário”",
        ),
        (
            {"field": {"field": {"column": "salary"}}, "operator": "equals", "values": ["muito"]},
            "precisa ser um número",
        ),
        (
            {
                "field": {"field": {"column": "admission_date"}},
                "operator": "equals",
                "values": ["ontem"],
            },
            "uma data AAAA-MM-DD",
        ),
        (
            {"field": {"field": {"column": "status"}}, "operator": "between", "values": ["A"]},
            "não vale",
        ),
        (
            {"field": {"field": {"column": "salary"}}, "operator": "between", "values": ["1"]},
            "dois valores",
        ),
        (
            {"field": {"field": {"column": "status"}}, "operator": "is_empty", "values": ["x"]},
            "não usa valores",
        ),
        ({"field": {"key": "x", "field": {"column": "status"}}, "operator": "is_empty"}, "um só"),
    ],
)
def test_filtros_errados(args: dict[str, Any], message: str) -> None:
    with pytest.raises(OperationError, match=message):
        run(blank(), add(root_field("full_name")), ("add_filter", args))


def test_ordem_agrupamento_e_totais() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        add(root_field("salary")),
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        (
            "set_sort",
            {
                "items": [
                    {"field": {"key": "salario"}, "direction": "desc"},
                    {"field": {"field": {"column": "admission_date"}}},
                ]
            },
        ),
        ("add_total", {"function": "sum", "of": {"key": "salario"}, "where": "both"}),
        ("add_total", {"function": "count", "where": "group", "label": "Pessoas"}),
    )
    data = dataset(doc)
    assert data["group_by"] == ["departamento_nome_do_departamento"]
    assert data["sort"] == [
        {"key": "salario", "dir": "desc"},
        {"key": "data_de_admissao", "dir": "asc"},
    ]
    assert data["aggregates"] == [
        {
            "key": "total_de_salario",
            "fn": "sum",
            "scope": "both",
            "label": "Total de Salário",
            "of": "salario",
        },
        {"key": "pessoas", "fn": "count", "scope": "group", "label": "Pessoas"},
    ]
    assert table(doc)["totals"] == ["total_de_salario"]
    assert table(doc)["group_subtotals"] == ["total_de_salario", "pessoas"]
    assert summaries[2:] == [
        "Agrupar por Nome do departamento",
        "Ordenar por Salário (maior → menor) e Data de admissão (mais antiga → mais recente)",
        "Incluir o total “Total de Salário” em cada grupo e no fim da tabela",
        "Incluir o total “Pessoas” em cada grupo",
    ]

    # Sem agrupar: os totais de grupo passam para o fim; o campo do agrupamento sai.
    doc, summaries = run(
        doc,
        ("set_grouping", {"fields": []}),
        ("set_sort", {"items": []}),
        ("remove_total", {"key": "total_de_salario"}),
    )
    data = dataset(doc)
    assert "group_by" not in data and "sort" not in data
    assert data["aggregates"] == [
        {"key": "pessoas", "fn": "count", "scope": "report", "label": "Pessoas"}
    ]
    assert table(doc)["totals"] == ["pessoas"]
    assert "group_subtotals" not in table(doc)
    assert [f["key"] for f in data["fields"]] == ["nome_completo", "salario"]
    assert data["joins"] == []
    assert summaries == [
        "Tirar o agrupamento",
        "Tirar a ordenação",
        "Retirar o total “Total de Salário”",
    ]


def test_totais_errados() -> None:
    doc, _ = run(blank(), add(root_field("full_name")))
    with pytest.raises(OperationError, match="agrupe antes"):
        run(doc, ("add_total", {"function": "count", "where": "group"}))
    with pytest.raises(OperationError, match="Só dá para somar"):
        run(doc, ("add_total", {"function": "sum", "of": {"key": "nome_completo"}}))
    with pytest.raises(OperationError, match="precisa do campo"):
        run(doc, ("add_total", {"function": "max"}))


def test_pagina_aparencia_e_textos() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        ("set_page", {"orientation": "landscape", "margins_mm": [10, 10, 10, 12.5]}),
        (
            "set_table_style",
            {"lines": "grid", "striped": True, "empty_message": "Ninguém encontrado"},
        ),
        ("set_title", {"text": "Colaboradores ativos"}),
        ("add_text", {"text": "Lista atualizada.", "placement": "before_table"}),
        (
            "add_text",
            {"kind": "heading", "text": "Observações", "placement": "after_table", "level": 3},
        ),
        ("add_text", {"area": "header", "text": "Empresa Demo"}),
        ("update_text", {"area": "body", "number": 2, "text": "Lista do mês."}),
        ("add_page_number", {"align": "center"}),
        ("remove_block", {"area": "header", "number": 1}),
    )
    assert doc["page"]["orientation"] == "landscape"
    assert doc["page"]["margins_mm"] == [10, 10, 10, 12.5]
    body = doc["layout"]["body"]
    assert [b["type"] for b in body] == ["heading", "paragraph", "data_table", "heading"]
    assert body[0]["content"] == [{"type": "text", "text": "Colaboradores ativos"}]
    assert body[1]["content"] == [{"type": "text", "text": "Lista do mês."}]
    assert body[2]["style"] == {"lines": "grid", "striped": True}
    assert body[2]["empty_message"] == "Ninguém encontrado"
    assert body[3]["level"] == 3
    assert doc["layout"]["header"] == []
    assert doc["layout"]["footer"] == [{"type": "page_number", "align": "center"}]
    assert summaries[1:] == [
        "Folha deitada (paisagem) e margens de 10, 10, 10 e 12,5 mm",
        "Tabela: grade, linhas alternadas e sem registros, mostrar “Ninguém encontrado”",
        "Título do relatório: “Colaboradores ativos”",
        "Incluir o texto “Lista atualizada.” no corpo",
        "Incluir o título “Observações” no corpo",
        "Incluir o texto “Empresa Demo” no cabeçalho",
        "Trocar o texto do corpo por “Lista do mês.”",
        "Mostrar o número da página no rodapé",
        "Retirar o texto “Empresa Demo” do cabeçalho",
    ]
    with pytest.raises(OperationError, match="tabela principal"):
        run(doc, ("remove_block", {"number": 3}))
    with pytest.raises(OperationError, match="não um título ou texto"):
        run(doc, ("update_text", {"number": 3, "text": "x"}))
    with pytest.raises(OperationError, match="Não há bloco 9"):
        run(doc, ("remove_block", {"number": 9}))


LOGO = "11111111-2222-3333-4444-555555555555"
OTHER = "66666666-2222-3333-4444-555555555555"
LOGOS = CompanyLogos("erp.cad_logo", (Logo("1", "Aurora", LOGO), Logo("2", "Boreal", OTHER)))


def test_logo_da_empresa_e_marca_dagua() -> None:
    wanted: list[tuple[str, dict[str, Any]]] = [
        ("set_watermark", {}),
        ("add_logo", {"align": "right", "width_pct": 15}),
        ("add_logo", {"area": "footer", "placement": "end"}),
    ]
    calls = [parse_operation(name, args) for name, args in wanted]
    doc, summaries = apply_operations(blank(), calls, CATALOG, logos=LOGOS)
    assert doc["page"]["watermark"] == {"image_id": LOGO, "opacity_pct": 15, "width_pct": 60}
    assert doc["layout"]["header"] == [
        {
            "type": "image",
            "image_id": LOGO,
            "width_pct": 15,
            "align": "right",
            "alt": "Logo da Aurora",
        }
    ]
    assert doc["layout"]["footer"][0]["width_pct"] == 20
    # Uma logo por empresa: sem dizer qual, a primeira; com o código ou o nome, a pedida.
    assert summaries == [
        "Marca d’água com a logo da Aurora no centro das páginas, clara (15%), "
        "ocupando 60% da largura",
        "Incluir a logo da Aurora no cabeçalho, à direita",
        "Incluir a logo da Aurora no rodapé, à esquerda",
    ]

    stronger = [
        parse_operation("set_watermark", {"opacity_pct": 50, "width_pct": 90, "company": "2"})
    ]
    doc, summaries = apply_operations(doc, stronger, CATALOG, logos=LOGOS)
    assert doc["page"]["watermark"] == {"image_id": OTHER, "opacity_pct": 50, "width_pct": 90}
    assert summaries[0].startswith("Marca d’água com a logo da Boreal")
    by_name = [parse_operation("add_logo", {"company": "boreal"})]
    doc, _ = apply_operations(doc, by_name, CATALOG, logos=LOGOS)
    assert doc["layout"]["header"][0]["image_id"] == OTHER
    unknown = [parse_operation("add_logo", {"company": "Sul"})]
    with pytest.raises(OperationError, match=r"Não há logo da empresa “Sul”\. Empresas: 1 = "):
        apply_operations(doc, unknown, CATALOG, logos=LOGOS)
    # Uma logo só: “a logo da empresa”.
    single = CompanyLogos("erp.logo", (Logo("", "Empresa", LOGO),))
    plain = [parse_operation("set_watermark", {})]
    _, summaries = apply_operations(blank(), plain, CATALOG, logos=single)
    assert summaries[0].startswith("Marca d’água com a logo da empresa no centro")
    doc, summaries = apply_operations(doc, [parse_operation("remove_watermark", {})], CATALOG)
    assert "watermark" not in doc["page"]
    assert summaries == ["Retirar a marca d’água"]

    with pytest.raises(OperationError, match="não tem marca d’água"):
        apply_operations(doc, [parse_operation("remove_watermark", {})], CATALOG)
    # Banco sem tabela de logo, ou a busca falhou: a IA recebe o motivo e explica.
    with pytest.raises(OperationError, match="Não encontrei uma tabela com a logo da empresa"):
        apply_operations(blank(), [parse_operation("set_watermark", {})], CATALOG)
    failed = CompanyLogos("erp.cad_logo", problem="não foi possível ler o banco (tempo esgotado)")
    with pytest.raises(OperationError, match=r"em erp.cad_logo: não foi possível ler o banco"):
        apply_operations(blank(), [parse_operation("set_watermark", {})], CATALOG, logos=failed)
    with pytest.raises(OperationError, match=r"opacity_pct"):
        parse_operation("set_watermark", {"opacity_pct": 90})


def test_campo_do_filtro_sem_o_field_em_volta() -> None:
    """Alguns modelos mandam `{"column": "status"}` direto onde vai `{"field": {...}}` (visto na
    avaliação com a IA de verdade): o sentido é o mesmo, e a proposta vale."""
    status = {"operator": "equals", "values": ["ACTIVE"]}
    wrapped = parse_operation("add_filter", {"field": {"field": {"column": "status"}}, **status})
    bare = parse_operation("add_filter", {"field": {"column": "status"}, **status})
    assert bare == wrapped
    linked = {"links": [{"via": ["department_id"], "table": "hr.departments"}], "column": "name"}
    grouping = parse_operation("set_grouping", {"fields": [linked]})
    assert grouping == parse_operation("set_grouping", {"fields": [{"field": linked}]})
    assert (
        run(blank(), ("add_filter", {"field": {"column": "status"}, **status}))[0]
        == run(blank(), ("add_filter", {"field": {"field": {"column": "status"}}, **status}))[0]
    )
    with pytest.raises(OperationError, match="Extra inputs are not permitted"):
        parse_operation("add_filter", {"field": {"key": "x", "column": "status"}, **status})


def test_formato_das_chamadas() -> None:
    with pytest.raises(OperationError, match="não é uma operação conhecida"):
        parse_operation("drop_table", {})
    with pytest.raises(OperationError, match="não são um JSON válido"):
        parse_operation("add_column", {"__raw__": "{oops"})
    with pytest.raises(OperationError, match=r"Argumentos inválidos em “move_column”: position"):
        parse_operation("move_column", {"key": "a", "position": 0})
    with pytest.raises(OperationError, match="sql: Extra inputs are not permitted"):
        parse_operation("set_title", {"text": "x", "sql": "DROP TABLE x"})

    operations, errors = parse_calls(
        [
            ToolCall("1", "set_title", {"text": "Oi"}),
            ToolCall("2", "nada", {}),
        ]
    )
    assert len(operations) == 1
    assert errors == ["Operação 2: “nada” não é uma operação conhecida."]


def test_ferramentas_para_a_ia() -> None:
    specs = tool_specs()
    assert len(specs) == 37
    assert len({spec.name for spec in specs}) == 37
    text = json.dumps([spec.parameters for spec in specs])
    for unsupported in ('"$ref"', '"$defs"', '"anyOf"', '"default"'):
        assert unsupported not in text

    def schema_titles(value: Any, *, in_properties: bool = False) -> int:
        if isinstance(value, list):
            return sum(schema_titles(item) for item in value)
        if not isinstance(value, dict):
            return 0
        own = 0 if in_properties else int("title" in value)
        return own + sum(
            schema_titles(item, in_properties=key == "properties") for key, item in value.items()
        )

    assert schema_titles([spec.parameters for spec in specs]) == 0
    rename = next(spec for spec in specs if spec.name == "rename_column")
    assert rename.parameters["required"] == ["key", "title"]
    assert rename.parameters["properties"]["title"] == {"maxLength": 120, "type": "string"}
    add_filter = next(spec for spec in specs if spec.name == "add_filter")
    assert add_filter.description.startswith("Mostra só os registros que atendem a uma condição")
    assert "num cálculo do relatório (pela key" in add_filter.description
    assert add_filter.parameters["required"] == ["field", "operator"]
    field = add_filter.parameters["properties"]["field"]
    assert field["properties"]["field"]["properties"]["links"]["items"]["required"] == [
        "via",
        "table",
    ]
    assert "between" in add_filter.parameters["properties"]["operator"]["enum"]
    assert "op" not in add_filter.parameters["properties"]


# --- Com o catálogo de verdade (banco fictício de RH) ------------------------------------------


async def test_proposta_completa_contra_o_catalogo(
    client: AsyncClient,
    session: AsyncSession,
    organization: Organization,
    source_id: str,  # noqa: F811
) -> None:
    catalog = await load_catalog_view(session, organization.id, uuid.UUID(source_id))
    assert catalog.table("hr.employees") is not None
    assert any(link.via == ("department_id",) for link in catalog.links_from(EMP))

    doc = blank(source_id)
    dataset(doc)["root"] = None
    operations, errors = parse_calls(
        [
            ToolCall("1", "set_base_table", {"table": "hr.employees"}),
            ToolCall("2", "add_column", {"field": {"column": "full_name"}}),
            ToolCall("3", "add_column", {"field": DEPT}),
            ToolCall("4", "add_column", {"field": {"column": "salary"}}),
            ToolCall(
                "5",
                "add_filter",
                {
                    "field": {"field": {"column": "status"}},
                    "operator": "equals",
                    "values": ["ACTIVE"],
                },
            ),
            ToolCall("6", "set_grouping", {"fields": [{"field": DEPT}]}),
            ToolCall(
                "7",
                "add_total",
                {"function": "sum", "of": {"field": {"column": "salary"}}, "where": "both"},
            ),
            ToolCall("8", "set_title", {"text": "Folha por departamento"}),
        ]
    )
    assert errors == []
    result = await check_proposal(session, organization.id, doc, operations)
    assert result.errors == [], result.errors
    assert result.ok
    assert result.summaries[0] == "Usar Colaboradores como tabela base"
    assert result.definition is not None
    columns = table(result.definition)["columns"]
    assert dataset(result.definition)["group_by"] == [columns[1]["key"]]

    # O documento final passa pela validação de uma edição manual (mesmas mensagens).
    bad = await check_proposal(
        session,
        organization.id,
        result.definition,
        [parse_operation("set_column_format", {"key": "nome_completo", "format": "currency_brl"})],
    )
    assert not bad.ok
    assert bad.errors and all("layout.body[1].columns[0].format" in e for e in bad.errors), (
        bad.errors
    )

    # Campo desligado no catálogo não existe para o Copilot.
    await session.execute(
        update(CatalogColumn).where(CatalogColumn.name == "cpf").values(enabled=False)
    )
    catalog = await load_catalog_view(session, organization.id, uuid.UUID(source_id))
    hidden = await check_proposal(
        session,
        organization.id,
        result.definition,
        [parse_operation("add_column", {"field": {"column": "cpf"}})],
        catalog=catalog,
    )
    assert hidden.errors == [
        "Operação 1: O campo “cpf” não existe em Colaboradores (hr.employees) ou não pode ser "
        "usado nos relatórios."
    ]


ADMISSION = {"name": "admissao", "field": {"column": "admission_date"}}
ANNIVERSARY = "add_years(admissao, year(today()) - year(admissao))"


def test_formula_vira_expressao() -> None:
    fields = {"a": {"field": {"table": "root", "column": "a"}}}

    def field(name: str) -> dict[str, Any]:
        if name not in fields:
            raise OperationError(f"sem {name}")
        return fields[name]

    a = fields["a"]
    assert parse_formula("a * 12 + 1.5", field) == {
        "fn": "add",
        "args": [{"fn": "multiply", "args": [a, {"value": 12}]}, {"value": 1.5}],
    }
    assert parse_formula("(a - 1) / -2", field) == {
        "fn": "divide",
        "args": [{"fn": "subtract", "args": [a, {"value": 1}]}, {"value": -2}],
    }
    assert parse_formula("concat(upper(a), ' - ', \"x\")", field) == {
        "fn": "concat",
        "args": [{"fn": "upper", "args": [a]}, {"value": " - "}, {"value": "x"}],
    }
    assert parse_formula("years_between(a, TODAY())", field) == {
        "fn": "years_between",
        "args": [a, {"fn": "today"}],
    }
    assert parse_formula("add_years('2024-02-29', 1)", field)["args"][0] == {"value": "2024-02-29"}

    # A conta em português (a mesma do editor).
    def name(ref: dict[str, Any]) -> str:
        return {"a": "Salário", "d": "Admissão"}[ref["column"]]

    d = {"field": {"table": "root", "column": "d"}}
    fields["d"] = d
    for formula, text in [
        ("round(a * 12 / 1.5, 2)", "((Salário × 12) ÷ 1,5), arredondado com 2 casas decimais"),
        ("add_years(d, 1)", "Admissão + 1 ano"),
        ("months_between(d, '2030-01-31')", "meses completos de Admissão até 31/01/2030"),
        ("day(d) + 1000", "dia de Admissão + 1.000"),
        (
            "concat(upper(a), ' - ', trim(a))",
            "juntar Salário em maiúsculas, “ - ”, Salário sem espaços nas pontas",
        ),
        ("coalesce(a, 0)", "Salário (se vazio: 0)"),
        ("somar_meses(d; 1)", "Admissão + 1 mês"),
        (
            "tempo_entre(hoje(); proximo_aniversario(d))",
            "tempo de hoje até próximo aniversário de Admissão, por extenso",
        ),
        ("interval_text(d, today())", "tempo desde Admissão até hoje, por extenso"),
        ("somar_dias(d; 90)", "Admissão + 90 dias"),
        ("dia_da_semana(d)", "dia da semana de Admissão"),
        ("nome_mes(d)", "nome do mês de Admissão"),
        ("formatar_data(d; 'MES DE AAAA')", "Admissão escrita como “mês de aaaa”"),
        ("primeira_palavra(a)", "primeira palavra de Salário"),
        ("depois_de(a; '@')", "o que vem depois de “@” em Salário"),
        ("sem_acentos(a)", "Salário sem acentos"),
        ("substituir(a; ' '; '-')", "Salário trocando “ ” por “-”"),
    ]:
        assert explain(parse_formula(formula, field), name) == text, formula

    # Fórmula livre do editor: campos entre colchetes, português, “;” e vírgula decimal, condições.
    def bracket(name: str) -> dict[str, Any]:
        return {"a": a, "Salário": a, "Admissão": d}[name]

    faixa = parse_formula(
        'se([Salário] > 5000; "Alto"; se([Salário] >= 1,5; “Médio”; "Baixo"))', bracket
    )
    assert faixa == {
        "fn": "if",
        "args": [
            {"fn": "gt", "args": [a, {"value": 5000}]},
            {"value": "Alto"},
            {
                "fn": "if",
                "args": [
                    {"fn": "ge", "args": [a, {"value": 1.5}]},
                    {"value": "Médio"},
                    {"value": "Baixo"},
                ],
            },
        ],
    }
    assert explain(faixa, name) == (
        "se Salário > 5.000, então “Alto”; senão (se Salário ≥ 1,5, então “Médio”; senão “Baixo”)"
    )
    logic = parse_formula(
        "se(não vazio([Admissão]) e anos_entre([Admissão]; hoje()) >= 5 ou [Salário] <> 0; 1; 0)",
        bracket,
    )
    assert logic["args"][0] == {
        "fn": "or",
        "args": [
            {
                "fn": "and",
                "args": [
                    {"fn": "not", "args": [{"fn": "is_empty", "args": [d]}]},
                    {
                        "fn": "ge",
                        "args": [
                            {"fn": "years_between", "args": [d, {"fn": "today"}]},
                            {"value": 5},
                        ],
                    },
                ],
            },
            {"fn": "ne", "args": [a, {"value": 0}]},
        ],
    }
    assert explain(logic, name).startswith("se (não (Admissão está vazio) e (anos completos")
    texts = parse_formula("juntar(esquerda([Salário]; 1); direita(a, 2); tamanho(a))", bracket)
    assert [arg["fn"] for arg in texts["args"]] == ["left", "right", "length"]
    for wrong, message in [
        ("", "vazia"),
        ("a +", "terminou antes"),
        ("a )", "Sobrou"),
        ("drop(a)", "não é uma função conhecida"),
        ("year(a, a)", "year recebe 1 argumento"),
        ("a $ 1", "Não entendi"),
        ("(" * 20 + "a" + ")" * 20, "níveis demais"),
    ]:
        with pytest.raises(FormulaError, match=message):
            parse_formula(wrong, field)


def test_campo_calculado() -> None:
    doc, summaries = run(
        blank(),
        add(root_field("full_name")),
        (
            "add_calculation",
            {
                "label": "Aniversário de empresa",
                "formula": ANNIVERSARY,
                "fields": [ADMISSION],
                "format": "date",
                "key": "aniversario",
            },
        ),
        (
            "add_calculation",
            {
                "label": "Anos de empresa",
                "formula": "years_between(admissao, today())",
                "fields": [ADMISSION],
                "position": 2,
            },
        ),
        ("set_sort", {"items": [{"field": {"key": "aniversario"}}]}),
    )
    admission = {"field": {"table": "root", "column": "admission_date"}}
    data = dataset(doc)
    assert data["calculated"] == [
        {
            "key": "aniversario",
            "label": "Aniversário de empresa",
            "expr": {
                "fn": "add_years",
                "args": [
                    admission,
                    {
                        "fn": "subtract",
                        "args": [
                            {"fn": "year", "args": [{"fn": "today"}]},
                            {"fn": "year", "args": [admission]},
                        ],
                    },
                ],
            },
            "format": "date",
        },
        {
            "key": "anos_de_empresa",
            "label": "Anos de empresa",
            "expr": {"fn": "years_between", "args": [admission, {"fn": "today"}]},
        },
    ]
    assert [c["key"] for c in table(doc)["columns"]] == [
        "nome_completo",
        "anos_de_empresa",
        "aniversario",
    ]
    assert data["sort"] == [{"key": "aniversario", "dir": "asc"}]
    # O resumo mostra a conta em português (a pessoa vê como o resultado sai antes de aplicar).
    assert summaries[1:3] == [
        "Incluir a coluna calculada “Aniversário de empresa” = Data de admissão + "
        "(ano de hoje − ano de Data de admissão) anos",
        "Incluir a coluna calculada “Anos de empresa” = anos completos desde Data de admissão "
        "até hoje",
    ]
    # Campo de tabela ligada: a junção entra junto; campo do relatório pela chave.
    doc, _ = run(
        doc,
        (
            "add_calculation",
            {
                "label": "Nome e departamento",
                "formula": "concat(nome_completo, ' - ', depto)",
                "fields": [{"name": "depto", "field": DEPT}],
                "as_column": False,
            },
        ),
    )
    assert dataset(doc)["joins"][0]["table"] == {"schema": "hr", "table": "departments"}
    assert len(table(doc)["columns"]) == 3

    with pytest.raises(OperationError, match="“salario” na fórmula não é um campo"):
        run(doc, ("add_calculation", {"label": "x", "formula": "salario * 2"}))
    with pytest.raises(OperationError, match="Fórmula de “x”: “sqrt” não é uma função"):
        run(doc, ("add_calculation", {"label": "x", "formula": "sqrt(2)"}))
    with pytest.raises(OperationError, match="já existe"):
        run(
            doc,
            ("add_calculation", {"label": "x", "formula": "1 + 1", "key": "aniversario"}),
        )


def test_filtro_por_calculo() -> None:
    """Aniversário de admissão nos próximos 30 dias: o cálculo pode ficar fora da tabela, só no
    filtro — e continua no relatório enquanto o filtro usar."""
    doc, _ = run(blank("s1"), add(root_field("full_name")))
    admission = {"name": "admissao", "field": root_field("admission_date")}
    doc, summaries = run(
        doc,
        (
            "add_calculation",
            {
                "label": "Dias até o aniversário",
                "formula": "days_between(today(), next_anniversary(admissao))",
                "fields": [admission],
                "key": "dias",
                "as_column": False,
            },
        ),
        (
            "add_filter",
            {"field": {"key": "dias"}, "operator": "less_or_equal", "values": ["30"]},
        ),
    )
    assert dataset(doc)["filter"]["items"] == [
        {"type": "condition", "operator": "less_or_equal", "calc": "dias", "value": 30}
    ]
    assert summaries[-1] == "Filtrar: Dias até o aniversário menor ou igual a 30"
    assert [c["key"] for c in table(doc)["columns"]] == ["nome_completo"]
    # Texto do cálculo: operadores de texto; número: não aceita “contém”.
    with pytest.raises(OperationError, match="“contains” não vale"):
        run(
            doc, ("add_filter", {"field": {"key": "dias"}, "operator": "contains", "values": ["3"]})
        )
    doc, _ = run(
        doc,
        (
            "add_calculation",
            {
                "label": "Mês",
                "formula": "month_name(admissao)",
                "fields": [admission],
                "key": "mes",
            },
        ),
        ("add_filter", {"field": {"key": "mes"}, "operator": "equals", "ask": True}),
    )
    [asked] = doc["data"]["parameters"]
    assert (asked["label"], asked["type"]) == ("Mês", "text")


def test_filtro_com_data_relativa() -> None:
    """“Admitidos nos últimos 90 dias”, “desligados no ano passado”: a data acompanha o dia em
    que o relatório roda (também agendado)."""
    doc, _ = run(blank("s1"), add(root_field("full_name")))
    admission = {"field": root_field("admission_date")}
    doc, summaries = run(
        doc,
        (
            "add_filter",
            {"field": admission, "operator": "greater_or_equal", "values": ["today-90"]},
        ),
        (
            "add_filter",
            {
                "field": admission,
                "operator": "between",
                "values": ["previous_year_start", "previous_year_end"],
            },
        ),
        ("add_filter", {"field": admission, "operator": "less_than", "values": ["Today + 1"]}),
    )
    assert [c["value"] for c in dataset(doc)["filter"]["items"]] == [
        {"relative": "today", "days": -90},
        [{"relative": "previous_year_start"}, {"relative": "previous_year_end"}],
        {"relative": "today", "days": 1},
    ]
    assert summaries == [
        "Filtrar: Data de admissão maior ou igual a hoje − 90 dias",
        "Filtrar: Data de admissão entre o início do ano passado e o fim do ano passado",
        "Filtrar: Data de admissão menor que hoje + 1 dia",
    ]
    with pytest.raises(OperationError, match="uma data AAAA-MM-DD"):
        run(doc, ("add_filter", {"field": admission, "operator": "equals", "values": ["ontem"]}))


def test_so_os_totais_por_grupo() -> None:
    """“Quantos colaboradores por departamento”: agrupa, conta e mostra uma linha por grupo."""
    doc, _ = run(blank("s1"), add(root_field("full_name")))
    with pytest.raises(OperationError, match="agrupe antes"):
        run(doc, ("set_summary", {}))
    doc, summaries = run(
        doc,
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        ("set_summary", {}),
    )
    assert table(doc)["summary"] is True
    assert table(doc)["group_subtotals"] == ["quantidade"]  # sem total, entra a quantidade
    assert summaries[-1] == (
        "Incluir o total “Quantidade” em cada grupo; tabela: só os totais de cada grupo, uma "
        "linha por grupo"
    )
    # Sem agrupamento, volta a listar.
    doc, _ = run(doc, ("set_grouping", {"fields": []}))
    assert "summary" not in table(doc)


def test_os_n_primeiros_e_os_grupos_pelos_totais() -> None:
    doc, _ = run(blank("s1"), add(root_field("full_name")), add(root_field("salary")))
    doc, summaries = run(
        doc,
        ("set_sort", {"items": [{"field": {"key": "salario"}, "direction": "desc"}]}),
        ("set_top", {"n": 10}),
    )
    assert table(doc)["top"] == 10
    assert summaries[-1] == "Tabela: só os 10 primeiros registros, pela ordem"

    # “Departamentos com média salarial acima de 5 mil, os de mais gente primeiro, só 3.”
    doc, summaries = run(
        doc,
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        (
            "add_group_filter",
            {
                "function": "avg",
                "of": {"key": "salario"},
                "operator": "greater_than",
                "values": ["5000"],
            },
        ),
        ("set_group_order", {"function": "count"}),
        ("set_top", {"n": 3}),
    )
    assert table(doc)["summary"] is True
    [average, count] = dataset(doc)["aggregates"]
    assert (average["fn"], average["of"], count["fn"]) == ("avg", "salario", "count")
    assert table(doc)["group_filter"] == [
        {"key": average["key"], "operator": "greater_than", "value": 5000.0}
    ]
    assert table(doc)["group_order"] == {"key": count["key"], "dir": "desc"}
    assert summaries[1:] == [
        "Incluir o total “Média de Salário” em cada grupo; Tabela: só os totais de cada "
        "grupo, uma linha por grupo; Só os grupos com Média de Salário maior que 5.000",
        "Incluir o total “Quantidade” em cada grupo; Grupos em ordem de Quantidade, do maior "
        "para o menor",
        "Tabela: só os 3 primeiros grupos, pela ordem",
    ]
    # O mesmo total não entra duas vezes.
    doc, _ = run(doc, ("set_group_order", {"function": "count", "direction": "asc"}))
    assert len(dataset(doc)["aggregates"]) == 2
    with pytest.raises(OperationError, match="Agrupe antes"):
        run(blank("s1"), add(root_field("full_name")), ("set_group_order", {"function": "count"}))


def test_agrupamento_pedido_depois_do_total_vem_antes() -> None:
    """A IA às vezes pede o total por grupo antes do agrupamento: aplica o agrupamento antes."""
    doc, summaries = run(
        blank("s1"),
        add(root_field("full_name")),
        ("add_total", {"function": "count", "where": "group"}),
        ("set_grouping", {"fields": [{"field": DEPT}]}),
    )
    assert dataset(doc)["group_by"] and table(doc)["group_subtotals"] == ["quantidade"]
    assert summaries[1].startswith("Agrupar por")
    # Agrupar por um cálculo criado depois do total: não dá para antecipar; erro no total.
    with pytest.raises(OperationError) as found:
        run(
            blank("s1"),
            add(root_field("full_name")),
            ("add_total", {"function": "count", "where": "group"}),
            ("add_calculation", {"label": "Mês", "formula": "1 + 1", "key": "mes"}),
            ("set_grouping", {"fields": [{"key": "mes"}]}),
        )
    assert found.value.index == 1


def test_percentual_do_total() -> None:
    doc, _ = run(
        blank("s1"),
        add(root_field("full_name")),
        add(root_field("salary")),
        ("set_grouping", {"fields": [{"field": DEPT}]}),
    )
    doc, summaries = run(
        doc,
        ("add_share", {"of": {"key": "salario"}, "within": "group"}),
        ("add_share", {"of": {"key": "salario"}, "label": "% da folha"}),
    )
    [payroll] = dataset(doc)["aggregates"]
    assert (payroll["fn"], payroll["scope"]) == ("sum", "both")  # um total serve aos dois
    assert table(doc)["shares"] == [
        {
            "key": "salario_no_grupo",
            "label": "% Salário no grupo",
            "total": payroll["key"],
            "within": "group",
        },
        {"key": "da_folha", "label": "% da folha", "total": payroll["key"], "within": "report"},
    ]
    assert summaries[0].startswith("Incluir o total “Total de Salário”")
    assert summaries[-1] == "Incluir a coluna “% da folha”: parte do total geral, em %"
    # Quantidade em %: só na tabela de totais; tirar o total tira o percentual.
    with pytest.raises(OperationError, match="só na tabela de totais"):
        run(doc, ("add_share", {"function": "count"}))
    doc, _ = run(doc, ("set_summary", {}), ("add_share", {"function": "count"}))
    assert table(doc)["shares"][-1]["within"] == "report"
    doc, _ = run(doc, ("remove_total", {"key": payroll["key"]}))
    assert [s["total"] for s in table(doc)["shares"]] == [table(doc)["shares"][0]["total"]]


def test_layout_pagina_por_grupo_cores_e_fichas() -> None:
    doc, _ = run(blank("s1"), add(root_field("full_name")), add(root_field("salary")))
    with pytest.raises(OperationError, match="agrupe antes"):
        run(doc, ("set_page_per_group", {}))
    doc, summaries = run(
        doc,
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        ("set_page_per_group", {}),
        (
            "add_highlight",
            {"column": {"key": "salario"}, "operator": "greater_than", "values": ["10000"]},
        ),
        (
            "add_highlight",
            {
                "column": {"key": "salario"},
                "operator": "between",
                "values": ["1000", "2000"],
                "color": "blue",
            },
        ),
    )
    assert table(doc)["page_per_group"] is True
    salary = next(c for c in table(doc)["columns"] if c["key"] == "salario")
    assert salary["highlights"] == [
        {"operator": "greater_than", "tone": "red", "value": 10000.0},
        {"operator": "between", "tone": "blue", "value": [1000.0, 2000.0]},
    ]
    assert summaries[1:] == [
        "Tabela: uma página para cada Nome do departamento",
        "Destacar em vermelho: Salário maior que 10.000",
        "Destacar em azul: Salário entre 1.000 e 2.000",
    ]

    # Fichas: a tabela vira uma ficha por registro, uma por página.
    doc, summaries = run(
        doc,
        (
            "make_records",
            {
                "title": {"key": "nome_completo"},
                "fields": [
                    {"key": "nome_completo"},
                    {"key": "salario"},
                    {"field": DEPT},
                ],
            },
        ),
    )
    body = doc["layout"]["body"]
    assert [b["type"] for b in body] == ["heading", "record_section"]
    records = body[1]
    assert records["page_break_between"] is True
    assert records["content"][0]["content"][0]["key"] == "nome_completo"
    assert [p["content"][0]["text"] for p in records["content"][1:]] == [
        "Salário: ",
        "Nome do departamento: ",
    ]
    assert summaries == [
        "Trocar a tabela por fichas (uma por página): Nome completo, Salário, Nome do departamento"
    ]


async def test_relatorio_de_aniversario_contra_o_catalogo(
    session: AsyncSession,
    organization: Organization,
    source_id: str,  # noqa: F811
) -> None:
    """O pedido do aniversário de empresa, do zero, passa pela validação de uma edição manual."""
    doc = blank(source_id)
    dataset(doc)["root"] = None
    operations, errors = parse_calls(
        [
            ToolCall("1", "set_base_table", {"table": "hr.employees"}),
            ToolCall("2", "add_column", {"field": {"column": "full_name"}}),
            ToolCall("3", "add_column", {"field": {"column": "admission_date"}}),
            ToolCall(
                "4",
                "add_calculation",
                {
                    "label": "Data da comemoração",
                    "formula": ANNIVERSARY,
                    "fields": [ADMISSION],
                    "format": "date",
                    "key": "comemoracao",
                },
            ),
            ToolCall(
                "5",
                "add_calculation",
                {
                    "label": "Anos de empresa",
                    "formula": "years_between(admissao, today())",
                    "fields": [ADMISSION],
                },
            ),
            ToolCall("6", "set_sort", {"items": [{"field": {"key": "comemoracao"}}]}),
        ]
    )
    assert errors == []
    result = await check_proposal(session, organization.id, doc, operations)
    assert result.errors == [], result.errors
    # Tipo errado: a validação de sempre explica.
    bad = await check_proposal(
        session,
        organization.id,
        doc,
        [
            *operations[:2],
            parse_operation(
                "add_calculation",
                {
                    "label": "Errado",
                    "formula": "add_years(nome, 1)",
                    "fields": [{"name": "nome", "field": {"column": "full_name"}}],
                },
            ),
        ],
    )
    assert any("add_years espera uma data" in error for error in bad.errors), bad.errors
    # Condição sozinha não vira coluna; dentro do se(…), vira.
    salary = [{"name": "salario", "field": {"column": "salary"}}]
    alone = await check_proposal(
        session,
        organization.id,
        doc,
        [
            *operations[:2],
            parse_operation(
                "add_calculation",
                {"label": "Alto", "formula": "[salario] > 5000", "fields": salary},
            ),
        ],
    )
    assert any("Uma condição sozinha não vira valor" in error for error in alone.errors)
    band = await check_proposal(
        session,
        organization.id,
        doc,
        [
            *operations[:2],
            parse_operation(
                "add_calculation",
                {
                    "label": "Faixa",
                    "formula": 'se([salario] > 5000; "Alto"; "Normal")',
                    "fields": salary,
                },
            ),
        ],
    )
    assert band.errors == []
    assert band.summaries[-1] == (
        "Incluir a coluna calculada “Faixa” = se Salário mensal > 5.000, então “Alto”; senão "
        "“Normal”"
    )


async def test_proposta_vazia_ou_sem_banco(
    session: AsyncSession, organization: Organization
) -> None:
    result = await check_proposal(session, organization.id, blank(), [])
    assert result.errors == ["A proposta não tem nenhuma operação."]
    doc = blank()
    dataset(doc)["source_id"] = None
    result = await check_proposal(
        session, organization.id, doc, [parse_operation("set_title", {"text": "x"})]
    )
    assert result.errors == ["O relatório não tem banco de dados escolhido."]


# --- Resposta com um número -----------------------------------------------------------------------


def number(*calls: tuple[str, dict[str, Any]]) -> tuple[dict[str, Any], str, list[str]]:
    operations = [parse_operation(name, args) for name, args in calls]
    doc, ask, how = number_document(blank(), operations, CATALOG)
    return doc, ask.label, how


ACTIVE = ("add_filter", {"field": {"column": "status"}, "operator": "equals", "values": ["ACTIVE"]})


def test_numero_monta_uma_conta_a_parte() -> None:
    """A conta é um relatório à parte (o aberto não muda): a lista de quem entra (o nome) e o
    total geral."""
    start, _ = run(blank(), ("add_column", {"field": {"column": "salary"}}))
    operations = [
        parse_operation("answer_number", {"label": "Ativos", "table": "hr.employees"}),
        parse_operation(*ACTIVE),
    ]
    doc, ask, how = number_document(start, operations, CATALOG)
    assert ask.label == "Ativos"
    assert how == [
        "Conta: quantidade de registros de Colaboradores",
        "Filtrar: Situação é igual a “ACTIVE”",
    ]
    dataset = doc["data"]["datasets"][0]
    assert dataset["source_id"] == start["data"]["datasets"][0]["source_id"]
    assert dataset["aggregates"] == [
        {"key": "ativos", "fn": "count", "scope": "report", "label": "Ativos"}
    ]
    assert dataset["filter"]["items"][0]["value"] == "ACTIVE"
    body = doc["layout"]["body"]
    assert body[0]["content"] == [{"type": "text", "text": "Ativos"}]
    assert [c["key"] for c in body[1]["columns"]] == ["nome_completo"]
    assert body[1]["totals"] == ["ativos"]
    # O relatório aberto continua igual.
    assert [c["key"] for c in start["layout"]["body"][1]["columns"]] == ["salario"]


def test_numero_com_soma_e_campos() -> None:
    doc, _, how = number(
        (
            "answer_number",
            {
                "label": "Folha dos ativos",
                "table": "hr.employees",
                "function": "sum",
                "of": {"column": "salary"},
                "columns": [{"column": "full_name"}, {"column": "status"}],
            },
        ),
        ACTIVE,
    )
    assert how[0] == "Conta: total de Salário em Colaboradores"
    columns = [c["key"] for c in doc["layout"]["body"][1]["columns"]]
    assert columns == ["nome_completo", "situacao", "salario"]
    aggregate = doc["data"]["datasets"][0]["aggregates"][0]
    assert (aggregate["fn"], aggregate["of"]) == ("sum", "salario")


@pytest.mark.parametrize(
    ("calls", "problem"),
    [
        (
            [
                ("answer_number", {"label": "X", "table": "hr.employees"}),
                ("set_title", {"text": "Y"}),
            ],
            "Operação 2: Com answer_number, use só add_filter",
        ),
        (
            [
                ("answer_number", {"label": "X", "table": "hr.employees"}),
                ("add_filter", {"field": {"column": "status"}, "operator": "equals", "ask": True}),
            ],
            "Operação 2: Numa resposta com número não dá para perguntar valores",
        ),
        (
            [("answer_number", {"label": "X", "table": "hr.employees", "function": "avg"})],
            "Operação 1: A conta “avg” precisa do campo (of).",
        ),
        (
            [("answer_number", {"label": "X", "table": "hr.nada"})],
            "A tabela “hr.nada” não está no catálogo.",
        ),
        (
            [
                ("answer_number", {"label": "X", "table": "hr.employees"}),
                ("answer_number", {"label": "Y", "table": "hr.employees"}),
            ],
            "Uma resposta com número tem um answer_number só.",
        ),
    ],
)
def test_numero_recusado(calls: list[tuple[str, dict[str, Any]]], problem: str) -> None:
    with pytest.raises(OperationError) as exc:
        number(*calls)
    assert str(exc.value).startswith(problem)


def test_numero_nao_entra_numa_proposta_de_mudanca() -> None:
    with pytest.raises(OperationError, match="answer_number não muda o relatório"):
        run(blank(), ("answer_number", {"label": "X", "table": "hr.employees"}))


# --- Gráficos -------------------------------------------------------------------------------------


def test_grafico_com_os_totais_de_cada_grupo() -> None:
    doc, _ = run(blank("s1"), add(root_field("full_name")), add(root_field("salary")))
    with pytest.raises(OperationError, match="agrupe antes"):
        run(doc, ("add_chart", {"kind": "bar"}))
    # O gráfico antes do agrupamento na proposta: o agrupamento passa para antes dele.
    doc, summaries = run(
        doc,
        ("add_chart", {"kind": "bar", "title": "Pessoas", "order": "value_desc", "top": 5}),
        ("set_grouping", {"fields": [{"field": DEPT}]}),
    )
    body = doc["layout"]["body"]
    assert [b["type"] for b in body] == ["heading", "data_table", "chart"]
    assert body[2] == {
        "type": "chart",
        "dataset": "dados",
        "kind": "bar",
        "value": "quantidade",
        "order": "value_desc",
        "show_values": True,
        "title": "Pessoas",
        "top": 5,
    }
    # A lista continua (sem set_summary); o total por grupo entrou.
    assert "summary" not in table(doc)
    assert table(doc)["group_subtotals"] == ["quantidade"]
    assert summaries == [
        "Agrupar por Nome do departamento",
        "Incluir o total “Quantidade” em cada grupo; Incluir um gráfico de barras: "
        "“Quantidade” por “Nome do departamento”",
    ]

    # Soma do salário, antes da tabela, reaproveitando o total que já existe.
    doc, _ = run(
        doc,
        ("add_total", {"function": "sum", "of": {"key": "salario"}, "where": "group"}),
        (
            "add_chart",
            {
                "kind": "pie",
                "function": "sum",
                "of": {"key": "salario"},
                "placement": "before_table",
            },
        ),
    )
    body = doc["layout"]["body"]
    assert [b["type"] for b in body] == ["heading", "chart", "data_table", "chart"]
    assert body[1]["value"] == "total_de_salario"
    assert len(doc["data"]["datasets"][0]["aggregates"]) == 2

    # Tirar o total leva o gráfico dele; desagrupar leva todos.
    removed, _ = run(doc, ("remove_total", {"key": "total_de_salario"}))
    assert [b["type"] for b in removed["layout"]["body"]] == ["heading", "data_table", "chart"]
    flat, _ = run(doc, ("set_grouping", {"fields": []}))
    assert [b["type"] for b in flat["layout"]["body"]] == ["heading", "data_table"]
    # O gráfico sai pelo número do bloco.
    _, summaries = run(doc, ("remove_block", {"area": "body", "number": 4}))
    assert summaries == ["Retirar o gráfico “Pessoas” do corpo"]


def test_grafico_numa_tabela_sem_colunas_liga_os_totais() -> None:
    doc = blank("s1")
    doc, _ = run(
        doc,
        ("set_grouping", {"fields": [{"field": DEPT}]}),
        ("add_chart", {"kind": "column"}),
    )
    assert table(doc)["summary"] is True
