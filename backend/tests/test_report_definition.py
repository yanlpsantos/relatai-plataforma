"""Documento do relatório: estrutura, conferência contra o catálogo e mensagens."""

import copy
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.organizations.models import Organization
from app.reports.validation import _path
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover

URL = "/api/v1/reports/validate"


def example(source_id: str) -> dict[str, Any]:
    """“Colaboradores ativos por departamento”, com gestor, anos de casa e totais."""
    return {
        "schema_version": 1,
        "page": {"orientation": "portrait"},
        "data": {
            "parameters": [
                {
                    "key": "admitidos_desde",
                    "label": "Admitidos a partir de",
                    "type": "date",
                    "required": False,
                }
            ],
            "datasets": [
                {
                    "key": "colaboradores",
                    "source_id": source_id,
                    "root": {"schema": "hr", "table": "employees"},
                    "joins": [
                        {
                            "key": "departamento",
                            "via": ["department_id"],
                            "table": {"schema": "hr", "table": "departments"},
                        },
                        {
                            "key": "cargo",
                            "via": ["position_id"],
                            "table": {"schema": "hr", "table": "positions"},
                        },
                        {
                            "key": "gestor",
                            "via": ["manager_id"],
                            "table": {"schema": "hr", "table": "employees"},
                        },
                    ],
                    "fields": [
                        {
                            "key": "matricula",
                            "ref": {"table": "root", "column": "registration_number"},
                        },
                        {"key": "nome", "ref": {"table": "root", "column": "full_name"}},
                        {"key": "departamento", "ref": {"table": "departamento", "column": "name"}},
                        {"key": "cargo", "ref": {"table": "cargo", "column": "title"}},
                        {
                            "key": "gestor",
                            "ref": {"table": "gestor", "column": "full_name"},
                            "label": "Gestor",
                        },
                        {
                            "key": "admissao",
                            "ref": {"table": "root", "column": "admission_date"},
                            "format": "date",
                        },
                        {
                            "key": "salario",
                            "ref": {"table": "root", "column": "salary"},
                            "format": "currency_brl",
                        },
                    ],
                    "calculated": [
                        {
                            "key": "anos_casa",
                            "label": "Anos de casa",
                            "expr": {
                                "fn": "years_between",
                                "args": [
                                    {"field": {"table": "root", "column": "admission_date"}},
                                    {"fn": "today"},
                                ],
                            },
                        }
                    ],
                    "filter": {
                        "op": "and",
                        "items": [
                            {
                                "type": "condition",
                                "field": {"table": "root", "column": "status"},
                                "operator": "equals",
                                "value": "ACTIVE",
                            },
                            {
                                "type": "condition",
                                "field": {"table": "root", "column": "admission_date"},
                                "operator": "greater_or_equal",
                                "param": "admitidos_desde",
                            },
                        ],
                    },
                    "sort": [{"key": "departamento"}, {"key": "nome"}],
                    "group_by": ["departamento"],
                    "aggregates": [
                        {"key": "quantidade", "fn": "count", "label": "Colaboradores"},
                        {
                            "key": "folha",
                            "fn": "sum",
                            "of": "salario",
                            "label": "Folha",
                            "format": "currency_brl",
                        },
                    ],
                }
            ],
        },
        "layout": {
            "header": [
                {
                    "type": "heading",
                    "level": 1,
                    "content": [{"type": "text", "text": "Colaboradores ativos por departamento"}],
                }
            ],
            "body": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Emitido em "},
                        {"type": "current_date"},
                        {"type": "text", "text": ". Total: "},
                        {"type": "aggregate", "dataset": "colaboradores", "key": "quantidade"},
                    ],
                },
                {
                    "type": "data_table",
                    "dataset": "colaboradores",
                    "columns": [
                        {"key": "matricula"},
                        {"key": "nome"},
                        {"key": "cargo"},
                        {"key": "gestor"},
                        {"key": "admissao"},
                        {"key": "anos_casa"},
                        {"key": "salario", "align": "right"},
                    ],
                    "group_subtotals": ["quantidade", "folha"],
                    "totals": ["quantidade", "folha"],
                },
            ],
            "footer": [{"type": "page_number"}],
        },
    }


@pytest.fixture
async def admin_token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def source_id(client: AsyncClient, admin_token: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, admin_token, hr_demo)
    await discover(client, admin_token, source, ["hr"])
    return source


async def check(client: AsyncClient, token: str, document: Any) -> dict[str, Any]:
    response = await client.post(URL, json=document, headers=auth_header(token))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def errors(result: dict[str, Any]) -> dict[str, str]:
    return {issue["path"]: issue["message"] for issue in result["errors"]}


def dataset(document: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = document["data"]["datasets"][0]
    return result


D = "data.datasets[0]"


async def test_the_example_report_is_valid(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    result = await check(client, admin_token, example(source_id))
    assert result == {"valid": True, "errors": [], "warnings": []}


async def test_structure_errors_are_translated(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    del document["layout"]
    document["data"]["datasets"][0]["key"] = "Colaboradores"
    document["data"]["datasets"][0]["cor"] = "azul"
    document["data"]["datasets"][0]["fields"][0]["format"] = "moeda"
    document["data"]["datasets"][0]["filter"]["items"][0]["operator"] = "parecido"
    result = await check(client, admin_token, document)
    assert result["valid"] is False
    found = errors(result)
    assert found["layout"] == "Campo obrigatório."
    assert found[f"{D}.cor"] == "Campo não reconhecido."
    assert found[f"{D}.key"].startswith("Use só letras minúsculas sem acento")
    assert found[f"{D}.fields[0].format"].startswith("Valor não permitido. Use um destes:")
    assert found[f"{D}.filter.items[0].operator"].startswith("Valor não permitido.")

    blocks = example(source_id)
    blocks["layout"]["body"][0]["type"] = "grafico"
    found = errors(await check(client, admin_token, blocks))
    assert found["layout.body[0]"].startswith("Tipo desconhecido: grafico.")


async def test_catalog_references(
    client: AsyncClient, session: AsyncSession, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    fields = dataset(document)["fields"]
    fields[1]["ref"]["column"] = "apelido"
    fields[2]["ref"]["table"] = "setor"
    dataset(document)["joins"][1]["via"] = ["company_id"]
    found = errors(await check(client, admin_token, document))
    assert found[f"{D}.fields[1].ref.column"] == "O campo apelido não existe em Colaboradores."
    assert found[f"{D}.fields[2].ref.table"] == (
        "“setor” não é a tabela principal (root) nem uma junção deste conjunto."
    )
    assert found[f"{D}.joins[1]"] == (
        "Não há ligação de Colaboradores para Cargos pelo(s) campo(s) company_id. "
        "Crie a ligação no catálogo da fonte."
    )

    # Escondidos no catálogo e ligações desligadas também não valem.
    await session.execute(
        update(CatalogColumn).where(CatalogColumn.name == "salary").values(enabled=False)
    )
    await session.execute(
        update(CatalogTable).where(CatalogTable.name == "positions").values(enabled=False)
    )
    await session.execute(
        update(CatalogRelationship)
        .where(CatalogRelationship.from_columns == ["manager_id"])
        .values(enabled=False)
    )
    await session.flush()
    found = errors(await check(client, admin_token, example(source_id)))
    assert found[f"{D}.fields[6].ref.column"] == (
        "O campo Salário mensal (Colaboradores) está marcado para não ser usado nos relatórios."
    )
    assert found[f"{D}.joins[1].table"] == (
        "A tabela Cargos está marcada para não ser usada nos relatórios."
    )
    assert found[f"{D}.joins[2]"] == (
        "A ligação de Colaboradores para Colaboradores (manager_id) está desligada no catálogo."
    )


async def test_filters_match_the_field_type(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    document["data"]["parameters"].append(
        {"key": "cargos", "label": "Cargos", "type": "integer", "multiple": True}
    )
    salary = {"table": "root", "column": "salary"}
    admission = {"table": "root", "column": "admission_date"}
    dataset(document)["filter"]["items"] += [
        {"type": "condition", "field": salary, "operator": "contains", "value": "10"},
        {"type": "condition", "field": salary, "operator": "between", "value": [1000]},
        {"type": "condition", "field": admission, "operator": "equals", "value": "31/12/2024"},
        {"type": "condition", "field": admission, "operator": "equals", "param": "cargos"},
        {"type": "condition", "field": salary, "operator": "greater_than", "param": "teto"},
        {
            "type": "group",
            "op": "or",
            "items": [
                {"type": "condition", "field": salary, "operator": "is_empty", "value": 1},
                {"type": "condition", "field": salary, "operator": "in_list", "param": "cargos"},
            ],
        },
    ]
    found = errors(await check(client, admin_token, document))
    base = f"{D}.filter.items"
    assert found[f"{base}[2].operator"] == (
        "“contém” não vale para número decimal. Use: “é igual a”, “é diferente de”, “maior que”, "
        "“menor que”, “maior ou igual a”, “menor ou igual a”, “está vazio”, “não está vazio”, "
        "“entre”, “está na lista”."
    )
    assert found[f"{base}[3].value"] == "“entre” precisa de dois valores: o inicial e o final."
    assert found[f"{base}[4].value"] == (
        "O valor “31/12/2024” precisa ser uma data válida (AAAA-MM-DD)."
    )
    assert found[f"{base}[5].param"] == (
        "O parâmetro “Cargos” é número inteiro, mas o campo é data."
    )
    assert found[f"{base}[6].param"] == "O parâmetro “teto” não foi declarado."
    assert found[f"{base}[7].items[0].value"] == "“está vazio” não usa valor."
    assert f"{base}[7].items[1].param" not in found  # lista com parâmetro múltiplo: ok


async def test_filters_on_calculations(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    """Filtro num cálculo do conjunto (idade, dias até o aniversário): pela chave, com o tipo do
    resultado da conta."""
    document = example(source_id)
    admission = {"field": {"table": "root", "column": "admission_date"}}
    dataset(document)["calculated"] += [
        {"key": "anos", "expr": {"fn": "years_between", "args": [admission, {"fn": "today"}]}},
        {"key": "mes", "expr": {"fn": "month_name", "args": [admission]}},
    ]
    salary = {"table": "root", "column": "salary"}
    dataset(document)["filter"]["items"] += [
        {"type": "condition", "calc": "anos", "operator": "greater_than", "value": 5},
        {"type": "condition", "calc": "mes", "operator": "equals", "value": "Março"},
        {"type": "condition", "calc": "anos", "operator": "contains", "value": "5"},
        {"type": "condition", "calc": "nada", "operator": "equals", "value": 1},
    ]
    found = errors(await check(client, admin_token, document))
    base = f"{D}.filter.items"
    first = len(dataset(example(source_id))["filter"]["items"])
    assert f"{base}[{first}].calc" not in found and f"{base}[{first + 1}].calc" not in found
    assert found[f"{base}[{first + 2}].operator"].startswith(
        "“contém” não vale para número inteiro"
    )
    assert found[f"{base}[{first + 3}].calc"] == (
        "O cálculo “nada” não existe neste conjunto de dados."
    )

    # Data relativa (“hoje − 90 dias”) só em datas.
    full_name = {"table": "root", "column": "full_name"}
    admitted = {"table": "root", "column": "admission_date"}
    today = {"relative": "today", "days": -90}
    dataset(document)["filter"]["items"] = [
        {"type": "condition", "field": admitted, "operator": "greater_or_equal", "value": today},
        {"type": "condition", "field": full_name, "operator": "equals", "value": today},
    ]
    found = errors(await check(client, admin_token, document))
    assert f"{base}[0].value" not in found
    assert found[f"{base}[1].value"] == "Data relativa (como “hoje”) só vale para datas."

    # Os dois, ou nenhum: erro de estrutura.
    dataset(document)["filter"]["items"] = [
        {"type": "condition", "calc": "anos", "field": salary, "operator": "equals", "value": 1},
        {"type": "condition", "operator": "equals", "value": 1},
    ]
    found = errors(await check(client, admin_token, document))
    both = "Informe o campo ou o cálculo do filtro (um dos dois)."
    assert (found[f"{base}[0]"], found[f"{base}[1]"]) == (both, both)


async def test_calculations_and_totals(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    name = {"field": {"table": "root", "column": "full_name"}}
    salary = {"field": {"table": "root", "column": "salary"}}
    dataset(document)["calculated"] += [
        {"key": "maiusculo", "expr": {"fn": "upper", "args": [salary]}},
        {"key": "arredondado", "expr": {"fn": "round", "args": [salary, {"value": 9}]}},
        {"key": "soma", "expr": {"fn": "add", "args": [salary]}},
        {"key": "nome_curto", "expr": {"fn": "trim", "args": [name]}, "format": "currency_brl"},
        {"key": "junto", "expr": {"fn": "concat", "args": [name, salary]}},
    ]
    dataset(document)["aggregates"] += [
        {"key": "soma_nomes", "fn": "sum", "of": "nome"},
        {"key": "media", "fn": "avg"},
    ]
    dataset(document)["group_by"] = []
    document["layout"]["body"][1]["totals"] = ["quantidade", "salario"]
    found = errors(await check(client, admin_token, document))
    calc = f"{D}.calculated"
    assert found[f"{calc}[1].expr.args[0]"] == (
        "A função upper espera texto, mas recebeu número decimal."
    )
    assert found[f"{calc}[2].expr.args[1]"] == "As casas decimais do arredondamento vão de 0 a 6."
    assert found[f"{calc}[3].expr.args"] == "A função add recebe 2 argumento(s)."
    assert found[f"{calc}[4].format"] == "O formato “currency_brl” não serve para texto."
    # Decimal e data viram texto de um jeito em cada banco: "juntar" aceita textos e inteiros.
    assert found[f"{calc}[5].expr.args[1]"] == (
        "A função concat espera textos ou números inteiros, mas recebeu número decimal."
    )
    assert found[f"{D}.aggregates[2].fn"] == "Soma e média só valem para números; “nome” é texto."
    assert found[f"{D}.aggregates[3].of"] == "Informe qual campo somar, calcular a média etc."
    assert found["layout.body[1].group_subtotals[0]"] == (
        "Subtotais de grupo precisam de um agrupamento no conjunto."
    )
    assert found["layout.body[1].totals[1]"] == "“salario” não é um total deste conjunto."


async def test_layout_rules_and_warnings(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    field = {"type": "field", "dataset": "colaboradores", "key": "nome"}
    document["layout"]["header"].append(copy.deepcopy(document["layout"]["body"][1]))
    document["layout"]["body"] += [
        {"type": "paragraph", "content": [field]},
        {"type": "record_section", "dataset": "fichas", "content": [{"type": "page_break"}]},
        {
            "type": "record_section",
            "dataset": "colaboradores",
            "content": [{"type": "heading", "content": [field]}],
            "page_break_between": True,
        },
    ]
    document["data"]["parameters"].append({"key": "sobra", "label": "Sobra", "type": "text"})
    dataset(document)["joins"].append(
        {"key": "empresa", "via": ["company_id"], "table": {"schema": "hr", "table": "companies"}}
    )
    result = await check(client, admin_token, document)
    found = errors(result)
    assert found["layout.header[1]"] == (
        "Tabelas de dados, fichas e gráficos ficam no corpo do relatório."
    )
    assert found["layout.body[2].content[0]"].startswith(
        "Campos de um registro só podem aparecer dentro de uma ficha"
    )
    assert found["layout.body[3].dataset"] == "O conjunto de dados “fichas” não foi declarado."
    assert not any(path.startswith("layout.body[4]") for path in found)  # ficha certa
    warnings = {issue["message"] for issue in result["warnings"]}
    assert warnings == {
        "O parâmetro “Sobra” não é usado em nenhum lugar.",
        "A junção “empresa” não é usada por nenhum campo ou filtro.",
    }


async def test_table_widths_and_style(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    table = document["layout"]["body"][1]
    table["style"] = {"lines": "grid", "striped": True, "compact": True}
    table["columns"][0]["width_pct"] = 60
    table["columns"][1]["width_pct"] = 40
    assert errors(await check(client, admin_token, document)) == {}

    table["columns"][2]["width_pct"] = 5
    found = errors(await check(client, admin_token, document))
    assert found == {
        "layout.body[1].columns": "As larguras das colunas somam mais de 100% da tabela."
    }

    table["style"] = {"lines": "dotted"}
    found = errors(await check(client, admin_token, document))
    assert "layout.body[1].style.lines" in found


async def test_parameter_of_a_broken_condition_still_counts_as_used(
    client: AsyncClient, admin_token: str, source_id: str
) -> None:
    document = example(source_id)
    dataset(document)["filter"]["items"][1]["field"]["column"] = "sumiu"
    result = await check(client, admin_token, document)
    assert "data.datasets[0].filter.items[1].field.column" in errors(result)
    assert not any("não é usado" in issue["message"] for issue in result["warnings"])


async def test_sources_of_other_organizations_are_not_found(
    client: AsyncClient,
    session: AsyncSession,
    make_user: UserFactory,
    source_id: str,
) -> None:
    other = Organization(name="Concorrente", slug="concorrente-relatorios")
    session.add(other)
    await session.flush()
    outsider = await login(client, (await make_user(role="admin", org=other)).email)
    found = errors(await check(client, outsider, example(source_id)))
    assert found == {f"{D}.source_id": "Fonte de dados não encontrada."}


@pytest.mark.parametrize(("role", "status"), [("analyst", 200), ("viewer", 403)])
async def test_who_can_validate(
    client: AsyncClient, make_user: UserFactory, source_id: str, role: str, status: int
) -> None:
    token = await login(client, (await make_user(role=role)).email)
    response = await client.post(URL, json=example(source_id), headers=auth_header(token))
    assert response.status_code == status


async def test_invalid_payloads(client: AsyncClient, admin_token: str) -> None:
    headers = {**auth_header(admin_token), "Content-Type": "application/json"}
    broken = await client.post(URL, content=b"{nao e json", headers=headers)
    assert broken.status_code == 400
    assert broken.json()["error"]["code"] == "invalid_json"

    huge = await client.post(URL, content=b" " * 1_000_001, headers=headers)
    assert huge.status_code == 413

    not_an_object = await check(client, admin_token, [1, 2])
    assert errors(not_an_object) == {"(documento)": "Formato inválido: era esperado um objeto."}


def test_union_tags_are_not_part_of_the_path() -> None:
    loc = ("layout", "body", 0, "heading", "content", 1, "field", "key")
    assert _path(loc) == "layout.body[0].content[1].key"
    loc2 = ("data", "datasets", 0, "calculated", 0, "expr", "fn", "args", 0, "field", "field")
    assert _path(loc2) == "data.datasets[0].calculated[0].expr.args[0].field"
