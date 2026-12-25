"""Motor de relatórios: grupos, subtotais, fichas, formatação e pré-visualização."""

import copy
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.connectors.base import ConnectionTestResult, FailureCategory
from app.connectors.session import ConnectorError
from app.query_engine import service as query_service
from app.reports import service as report_service
from app.reports.formatting import aggregate_format, format_value
from app.reports.parameters import local_today
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example

URL = "/api/v1/reports/preview"


# --- Formatação ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "fmt", "kind", "expected"),
    [
        (None, "currency_brl", None, ""),
        (10234, None, "integer", "10234"),  # inteiro sem formato: código, sem separador
        (1234, "integer", None, "1.234"),
        (Decimal("1234567.891"), None, "decimal", "1.234.567,89"),
        (Decimal("0.005"), "decimal", None, "0,01"),  # meio arredonda para cima
        (Decimal("-0.005"), "decimal", None, "-0,01"),
        (0, "decimal", None, "0,00"),
        (Decimal("1234.5"), "currency_brl", None, "R$ 1.234,50"),
        (Decimal("-1234.5"), "currency_brl", None, "-R$ 1.234,50"),
        (Decimal("15.3"), "percent", None, "15,3%"),
        (15, "percent", None, "15%"),
        (Decimal("15.456"), "percent", None, "15,46%"),
        (date(2025, 12, 31), None, "date", "31/12/2025"),
        (datetime(2025, 12, 31, 14, 30, 59), None, "datetime", "31/12/2025 14:30"),
        (datetime(2025, 12, 31, 14, 30), "date", None, "31/12/2025"),
        (time(8, 5), None, "time", "08:05"),
        (1234567890, "cpf", None, "012.345.678-90"),  # zeros à esquerda
        ("123.456.789-01", "cpf", None, "123.456.789-01"),
        ("12345678901", "cpf", None, "123.456.789-01"),
        ("não é cpf", "cpf", None, "não é cpf"),
        ("12345678000190", "cnpj", None, "12.345.678/0001-90"),
        (True, None, "boolean", "Sim"),
        (0, "yes_no", None, "Não"),
        ("ACTIVE", None, "text", "ACTIVE"),
    ],
)
def test_formats(value: Any, fmt: str | None, kind: str | None, expected: str) -> None:
    assert format_value(value, fmt, kind) == expected


def test_aggregate_formats() -> None:
    assert aggregate_format("count", None) == "integer"
    assert aggregate_format("sum", "integer") == "integer"  # somas com separador
    assert aggregate_format("avg", "integer") == "decimal"
    assert aggregate_format("max", "date") == "date"
    assert format_value(2696711, aggregate_format("count", None)) == "2.696.711"


# --- Pré-visualização com o RH Demo ------------------------------------------------------------


@pytest.fixture
async def token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def source_id(client: AsyncClient, token: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, token, hr_demo)
    await discover(client, token, source, ["hr"])
    return source


async def preview(
    client: AsyncClient, token: str, document: dict[str, Any], values: Any = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"definition": document}
    if values is not None:
        body["values"] = values
    response = await client.post(URL, json=body, headers=auth_header(token))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def field(key: str) -> dict[str, str]:
    return {"type": "field", "dataset": "colaboradores", "key": key}


def text(block: dict[str, Any]) -> str:
    return "".join(run["text"] for run in block["content"])


def rows_of(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Todas as linhas, descendo pelos grupos."""
    found = []
    for item in items:
        found += [item] if item["type"] == "row" else rows_of(item["items"])
    return found


async def test_example_report(
    client: AsyncClient, session: AsyncSession, token: str, source_id: str
) -> None:
    report = await preview(client, token, example(source_id))
    assert text(report["header"][0]) == "Colaboradores ativos por departamento"
    today = local_today().strftime("%d/%m/%Y")
    assert text(report["body"][0]) == f"Emitido em {today}. Total: 501"
    assert report["footer"] == [{"type": "page_number", "align": "right"}]

    table = report["body"][1]
    assert [(c["title"], c["align"]) for c in table["columns"]] == [
        ("Matrícula", "right"),
        ("Nome completo", "left"),
        ("Nome do cargo", "left"),
        ("Gestor", "left"),
        ("Data de admissão", "left"),
        ("Anos de casa", "right"),
        ("Salário mensal", "right"),
    ]
    assert table["style"] == {"lines": "rows", "striped": False, "compact": False}  # padrão
    assert (table["shown"], table["total"], table["truncated"], table["notice"]) == (
        501,
        501,
        False,
        None,
    )
    groups = table["items"]
    assert len(groups) == 10  # departamentos com colaboradores ativos
    assert [g["value"]["text"] for g in groups] == sorted(g["value"]["text"] for g in groups)
    for group in groups:
        assert group["title"] == f"Nome do departamento: {group['value']['text']}"
        count, payroll = group["subtotals"]
        assert (count["label"], payroll["label"]) == ("Colaboradores", "Folha")
        assert int(count["cell"]["value"]) == len(group["items"])
        assert Decimal(payroll["cell"]["value"]) == sum(
            Decimal(row["cells"][6]["value"]) for row in group["items"]
        )
    first = groups[0]["items"][0]["cells"]
    assert first[0]["text"] == str(first[0]["value"])  # matrícula sem separador
    assert first[6]["text"].startswith("R$ ")
    assert date.fromisoformat(first[4]["value"]).strftime("%d/%m/%Y") == first[4]["text"]
    assert [(t["label"], t["cell"]["text"]) for t in table["totals"]] == [
        ("Colaboradores", "501"),
        ("Folha", "R$ 2.696.711,16"),
    ]

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "report.previewed"))
    assert event is not None
    assert event.details["datasets"] == {"colaboradores": {"shown": 501, "total": 501}}
    assert event.details["data_sources"] == ["RH postgresql"]


async def test_groups_in_two_levels(client: AsyncClient, token: str, source_id: str) -> None:
    document = example(source_id)
    dataset = document["data"]["datasets"][0]
    dataset["joins"].append(
        {"key": "empresa", "via": ["company_id"], "table": {"schema": "hr", "table": "companies"}}
    )
    dataset["fields"].append(
        {"key": "empresa", "ref": {"table": "empresa", "column": "trade_name"}, "label": "Empresa"}
    )
    dataset["group_by"] = ["empresa", "departamento"]
    table = (await preview(client, token, document))["body"][1]

    companies = table["items"]
    assert len(companies) == 2
    total = 0
    for company in companies:
        assert company["level"] == 1 and company["title"].startswith("Empresa: ")
        departments = company["items"]
        assert all(d["level"] == 2 and d["type"] == "group" for d in departments)
        # Subtotal da empresa = soma dos subtotais dos seus departamentos = suas linhas.
        company_count = int(company["subtotals"][0]["cell"]["value"])
        assert company_count == sum(int(d["subtotals"][0]["cell"]["value"]) for d in departments)
        assert company_count == len(rows_of(departments))
        total += company_count
    assert total == 501


async def test_summary_table_one_line_per_group(
    client: AsyncClient, token: str, source_id: str
) -> None:
    """“Quantos por departamento”: só os totais de cada grupo, uma linha por grupo, vindos das
    consultas de totais (todos os grupos, mesmo com poucas linhas buscadas)."""
    detailed = (await preview(client, token, example(source_id)))["body"][1]
    expected = {
        g["value"]["text"]: tuple(t["cell"]["text"] for t in g["subtotals"])
        for g in detailed["items"]
    }
    document = example(source_id)
    document["layout"]["body"][1]["summary"] = True
    document["data"]["datasets"][0]["limit"] = 10  # não importa: as linhas não aparecem
    table = (await preview(client, token, document))["body"][1]
    assert [(c["title"], c["align"]) for c in table["columns"]] == [
        ("Nome do departamento", "left"),
        ("Colaboradores", "right"),
        ("Folha", "right"),
    ]
    got = {
        row["cells"][0]["text"]: tuple(c["text"] for c in row["cells"][1:])
        for row in table["items"]
    }
    assert got == expected
    names = [row["cells"][0]["text"] for row in table["items"]]
    assert names == sorted(names)  # ordem alfabética
    assert (table["shown"], table["total"], table["truncated"], table["notice"]) == (
        10,
        501,
        False,
        None,
    )
    assert [(t["label"], t["cell"]["text"]) for t in table["totals"]] == [
        ("Colaboradores", "501"),
        ("Folha", "R$ 2.696.711,16"),
    ]

    # Dois níveis: empresa e departamento, em ordem decrescente de empresa.
    two = _two_levels(source_id, "hr")
    two["layout"]["body"][1]["summary"] = True
    two["data"]["datasets"][0]["sort"] = [{"key": "empresa", "dir": "desc"}]
    table = (await preview(client, token, two))["body"][1]
    assert [c["key"] for c in table["columns"]][:2] == ["empresa", "departamento"]
    companies = [row["cells"][0]["text"] for row in table["items"]]
    assert companies == sorted(companies, reverse=True)
    assert sum(int(row["cells"][2]["value"]) for row in table["items"]) == 501

    # Agrupado por um cálculo, sem nenhum campo listado: “quantos em cada situação”.
    by_status = example(source_id)
    data = by_status["data"]["datasets"][0]
    status = {"field": {"table": "root", "column": "status"}}
    data.update(
        fields=[],
        joins=[],
        filter=None,
        sort=[],
        calculated=[
            {
                "key": "situacao",
                "label": "Situação",
                "expr": {
                    "fn": "if",
                    "args": [
                        {"fn": "eq", "args": [status, {"value": "ACTIVE"}]},
                        {"value": "Ativo"},
                        {"value": "Outros"},
                    ],
                },
            }
        ],
        group_by=["situacao"],
        aggregates=[{"key": "n", "fn": "count", "scope": "group", "label": "Quantidade"}],
    )
    by_status["layout"]["header"] = []
    by_status["layout"]["body"] = [
        {
            "type": "data_table",
            "dataset": data["key"],
            "columns": [],
            "group_subtotals": ["n"],
            "summary": True,
        }
    ]
    table = (await preview(client, token, by_status))["body"][0]
    assert [[c["text"] for c in row["cells"]] for row in table["items"]] == [
        ["Ativo", "501"],
        ["Outros", "99"],
    ]

    # Sem agrupamento ou sem total por grupo, não dá.
    flat = example(source_id)
    flat["layout"]["body"][1]["summary"] = True
    flat["layout"]["body"][1]["group_subtotals"] = []
    response = await client.post(URL, json={"definition": flat}, headers=auth_header(token))
    assert response.status_code == 422
    assert "inclua um total por grupo" in response.text


async def test_only_the_first_n(client: AsyncClient, token: str, source_id: str) -> None:
    """“Os 10 maiores salários”: a ordem do relatório e só os 10 primeiros; os totais contam só
    eles (também os de cada grupo)."""
    everyone = example(source_id)
    data = everyone["data"]["datasets"][0]
    data.update(group_by=[], sort=[{"key": "salario", "dir": "desc"}])
    table = everyone["layout"]["body"][1]
    table.pop("group_subtotals")
    full = (await preview(client, token, everyone))["body"][1]
    salaries = [Decimal(row["cells"][6]["value"]) for row in rows_of(full["items"])]
    table["top"] = 10
    data["aggregates"][0]["scope"] = data["aggregates"][1]["scope"] = "report"
    got = (await preview(client, token, everyone))["body"][1]
    shown = [Decimal(row["cells"][6]["value"]) for row in rows_of(got["items"])]
    assert shown == sorted(salaries, reverse=True)[:10]
    assert (got["shown"], got["truncated"], got["notice"]) == (10, False, None)
    count, payroll = got["totals"]
    assert int(count["cell"]["value"]) == 10
    assert Decimal(payroll["cell"]["value"]) == sum(shown)

    # Com grupos: os subtotais de cada grupo também contam só o que aparece.
    grouped = example(source_id)
    grouped["layout"]["body"][1]["top"] = 30
    got = (await preview(client, token, grouped))["body"][1]
    assert len(rows_of(got["items"])) == 30
    for group in got["items"]:
        assert int(group["subtotals"][0]["cell"]["value"]) == len(group["items"])
    assert int(got["totals"][0]["cell"]["value"]) == 30


async def test_groups_filtered_ordered_and_cut(
    client: AsyncClient, token: str, source_id: str
) -> None:
    """Tabela de totais: “departamentos com folha acima de 300 mil”, os de mais gente primeiro,
    só os 3 primeiros; o total geral soma só os que aparecem."""
    document = example(source_id)
    table = document["layout"]["body"][1]
    table["summary"] = True
    every = (await preview(client, token, document))["body"][1]["items"]
    payrolls = {
        row["cells"][0]["text"]: (int(row["cells"][1]["value"]), Decimal(row["cells"][2]["value"]))
        for row in every
    }
    table["group_filter"] = [{"key": "folha", "operator": "greater_than", "value": 300000}]
    table["group_order"] = {"key": "quantidade", "dir": "desc"}
    got = (await preview(client, token, document))["body"][1]
    rich = sorted(
        (name for name, (_, payroll) in payrolls.items() if payroll > 300000),
        key=lambda name: -payrolls[name][0],
    )
    assert [row["cells"][0]["text"] for row in got["items"]] == rich
    table["top"] = 3
    got = (await preview(client, token, document))["body"][1]
    assert [row["cells"][0]["text"] for row in got["items"]] == rich[:3]
    count, payroll = got["totals"]
    assert int(count["cell"]["value"]) == sum(payrolls[name][0] for name in rich[:3])
    assert Decimal(payroll["cell"]["value"]) == sum(payrolls[name][1] for name in rich[:3])

    # Filtro nos grupos só na tabela de totais; e por um total que está na tabela.
    table["summary"] = False
    response = await client.post(URL, json={"definition": document}, headers=auth_header(token))
    assert response.status_code == 422 and "só vale com" in response.text
    table["summary"] = True
    table["group_filter"] = [{"key": "nada", "operator": "greater_than", "value": 1}]
    response = await client.post(URL, json={"definition": document}, headers=auth_header(token))
    assert response.status_code == 422 and "não é um total por grupo" in response.text


async def test_share_of_the_total(client: AsyncClient, token: str, source_id: str) -> None:
    """“% do salário de cada um no departamento” e “% de cada departamento na folha”."""
    document = example(source_id)
    table = document["layout"]["body"][1]
    table["shares"] = [
        {"key": "pct_depto", "total": "folha", "within": "group", "label": "% no depto"},
        {"key": "pct_geral", "total": "folha"},
    ]
    got = (await preview(client, token, document))["body"][1]
    assert [c["title"] for c in got["columns"]][-2:] == ["% no depto", "% do total"]
    assert got["columns"][-1]["format"] == "percent"
    grand = Decimal(got["totals"][1]["cell"]["value"])
    for group in got["items"]:
        payroll = Decimal(group["subtotals"][1]["cell"]["value"])
        shares = [Decimal(row["cells"][-2]["value"]) for row in group["items"]]
        assert abs(sum(shares, Decimal(0)) - 100) < Decimal("0.1") * len(shares)
        for row in group["items"]:
            salary = Decimal(row["cells"][6]["value"])
            assert Decimal(row["cells"][-2]["value"]) == round(salary / payroll * 100, 2)
            assert Decimal(row["cells"][-1]["value"]) == round(salary / grand * 100, 2)
    first = got["items"][0]["items"][0]["cells"][-1]["text"]
    assert first.endswith("%")

    # Na tabela de totais: cada departamento no total — de gente e da folha.
    table["summary"] = True
    table["shares"] = [
        {"key": "pct_gente", "total": "quantidade", "label": "% das pessoas"},
        {"key": "pct_folha", "total": "folha", "label": "% da folha"},
    ]
    got = (await preview(client, token, document))["body"][1]
    people: list[Decimal] = [Decimal(row["cells"][3]["value"]) for row in got["items"]]
    assert abs(sum(people, Decimal(0)) - 100) < Decimal("0.1")
    for row in got["items"]:
        count = Decimal(row["cells"][1]["value"])
        assert Decimal(row["cells"][3]["value"]) == round(count / 501 * 100, 2)

    # O percentual é sobre soma (ou quantidade, na tabela de totais), e “do grupo” não vale
    # na tabela de totais.
    table["shares"] = [{"key": "x", "total": "folha", "within": "group"}]
    response = await client.post(URL, json={"definition": document}, headers=auth_header(token))
    assert response.status_code == 422 and "sobre o total geral" in response.text
    table["summary"] = False
    table["shares"] = [{"key": "x", "total": "quantidade"}]
    response = await client.post(URL, json={"definition": document}, headers=auth_header(token))
    assert response.status_code == 422 and "total de soma" in response.text


async def test_cells_colored_by_value(client: AsyncClient, token: str, source_id: str) -> None:
    """“Salários acima de 10 mil em vermelho, abaixo de 3 mil em azul.”"""
    document = example(source_id)
    table = document["layout"]["body"][1]
    table["columns"][6]["highlights"] = [
        {"operator": "greater_than", "value": 10000, "tone": "red"},
        {"operator": "less_than", "value": 3000, "tone": "blue"},
    ]
    table["columns"][4]["highlights"] = [
        {"operator": "less_than", "value": "2010-01-01", "tone": "amber"}
    ]
    got = (await preview(client, token, document))["body"][1]
    seen = set()
    for row in rows_of(got["items"]):
        salary = Decimal(row["cells"][6]["value"])
        expected = "red" if salary > 10000 else "blue" if salary < 3000 else None
        tones = row["tones"] or [None] * 7
        assert tones[6] == expected
        admitted = date.fromisoformat(row["cells"][4]["value"])
        assert tones[4] == ("amber" if admitted < date(2010, 1, 1) else None)
        seen.add(expected)
    assert seen == {"red", "blue", None}

    # Regras que não servem para o campo.
    table["columns"][1]["highlights"] = [{"operator": "greater_than", "value": 1}]
    response = await client.post(URL, json={"definition": document}, headers=auth_header(token))
    assert response.status_code == 422 and "só valem para números e datas" in response.text


async def test_cut_rows_keep_full_totals(
    client: AsyncClient, token: str, source_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = example(source_id)
    document["data"]["datasets"][0]["limit"] = 100
    table = (await preview(client, token, document))["body"][1]
    assert (table["shown"], table["total"], table["truncated"]) == (100, 501, True)
    assert table["notice"] == (
        "Mostrando 100 de 501 registros. O último grupo pode aparecer incompleto; os subtotais e "
        "o total contam todos os registros."
    )
    assert len(rows_of(table["items"])) == 100
    assert table["totals"][0]["cell"]["text"] == "501"

    # A prévia tem teto próprio, abaixo do limite do relatório.
    monkeypatch.setattr(report_service, "SCREEN_MAX_ROWS", 20)
    table = (await preview(client, token, example(source_id)))["body"][1]
    assert (table["shown"], table["total"]) == (20, 501)


async def test_records_parameters_and_empty(
    client: AsyncClient, token: str, source_id: str
) -> None:
    document = example(source_id)
    document["data"]["parameters"].append(
        {
            "key": "situacao",
            "label": "Situação",
            "type": "text",
            "default": "ON_LEAVE",
            "options": [
                {"value": "ACTIVE", "label": "Ativo"},
                {"value": "ON_LEAVE", "label": "Afastado"},
            ],
        }
    )
    dataset = document["data"]["datasets"][0]
    dataset["filter"]["items"][0] = {
        "type": "condition",
        "field": {"table": "root", "column": "status"},
        "operator": "equals",
        "param": "situacao",
    }
    document["layout"]["body"] = [
        {
            "type": "paragraph",
            "content": [
                {"type": "text", "text": "Situação: "},
                {"type": "parameter", "key": "situacao"},
            ],
        },
        {
            "type": "record_section",
            "dataset": "colaboradores",
            "page_break_between": True,
            "content": [
                {"type": "heading", "level": 2, "content": [field("nome")]},
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Salário: ", "marks": ["bold"]},
                        field("salario"),
                    ],
                },
            ],
        },
    ]
    report = await preview(client, token, document, {"admitidos_desde": "2000-01-01"})
    assert text(report["body"][0]) == "Situação: Afastado"  # o rótulo, não ON_LEAVE
    assert {p["key"]: p["text"] for p in report["parameters"]} == {
        "admitidos_desde": "01/01/2000",
        "situacao": "Afastado",
    }
    section = report["body"][1]
    assert (section["page_break_between"], len(section["records"])) == (True, 27)
    record = section["records"][0]["content"]
    assert record[1]["content"][0] == {"text": "Salário: ", "marks": ["bold"]}
    assert record[1]["content"][1]["text"].startswith("R$ ")

    nobody = await preview(client, token, document, {"admitidos_desde": "2099-01-01"})
    assert nobody["body"][1]["records"] == []
    assert nobody["body"][1]["empty_message"] == "Nenhum registro encontrado."

    table_doc = example(source_id)
    table_doc["layout"]["body"][1]["empty_message"] = "Ninguém admitido no período."
    empty = await preview(client, token, table_doc, {"admitidos_desde": "2099-01-01"})
    table = empty["body"][1]
    assert (table["items"], table["empty_message"]) == ([], "Ninguém admitido no período.")
    assert table["totals"][0]["cell"]["text"] == "0"


async def test_problems(
    client: AsyncClient,
    make_user: UserFactory,
    token: str,
    source_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_answer = await client.post(
        URL,
        json={"definition": example(source_id), "values": {"admitidos_desde": "ontem"}},
        headers=auth_header(token),
    )
    assert bad_answer.status_code == 422
    assert bad_answer.json()["error"]["code"] == "invalid_parameters"

    broken = copy.deepcopy(example(source_id))
    broken["layout"]["body"][1]["dataset"] = "outro"
    response = await client.post(URL, json={"definition": broken}, headers=auth_header(token))
    assert response.json()["error"]["code"] == "invalid_definition"

    def offline(*_: Any) -> Any:
        raise ConnectorError(ConnectionTestResult.failure(FailureCategory.TIMEOUT, "timed out"))

    monkeypatch.setattr(query_service, "run_dataset", offline)
    response = await client.post(
        URL, json={"definition": example(source_id)}, headers=auth_header(token)
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "source_unavailable"
    assert error["details"]["data_source"] == "RH postgresql"

    # Montar um relatório livre é criar relatório: quem só executa não pré-visualiza documentos.
    viewer = await login(client, (await make_user(role="viewer")).email)
    response = await client.post(
        URL, json={"definition": example(source_id)}, headers=auth_header(viewer)
    )
    assert response.status_code == 403


def _two_levels(source_id: str, schema: str) -> dict[str, Any]:
    document = example(source_id)
    dataset = document["data"]["datasets"][0]
    dataset["joins"].append(
        {"key": "empresa", "via": ["company_id"], "table": {"schema": "hr", "table": "companies"}}
    )
    dataset["fields"].append(
        {"key": "empresa", "ref": {"table": "empresa", "column": "trade_name"}}
    )
    dataset["group_by"] = ["empresa", "departamento"]
    for ref in [dataset["root"], *(join["table"] for join in dataset["joins"])]:
        ref["schema"] = schema
    return document


def _outline(items: list[dict[str, Any]]) -> list[Any]:
    """Grupos, subtotais e linhas como texto (o que a pessoa vê)."""
    out: list[Any] = []
    for item in items:
        if item["type"] == "row":
            out.append(tuple(cell["text"] for cell in item["cells"]))
        else:
            subtotals = tuple(total["cell"]["text"] for total in item["subtotals"])
            out.append(
                (item["value"]["text"], subtotals, sorted(_outline(item["items"]), key=repr))
            )
    return sorted(out, key=repr)


async def test_same_report_in_every_database(
    client: AsyncClient, token: str, source_id: str, demo_engine: Any
) -> None:
    expected = (await preview(client, token, _two_levels(source_id, "hr")))["body"][1]
    other = await create_source(client, token, demo_engine.connection())
    schemas = await client.get(f"/api/v1/datasources/{other}/schemas", headers=auth_header(token))
    [schema] = [s["name"] for s in schemas.json() if s["tables"] == 4]
    await discover(client, token, other, [schema])
    got = (await preview(client, token, _two_levels(other, schema)))["body"][1]
    assert _outline(got["items"]) == _outline(expected["items"])
    assert got["totals"] == expected["totals"]

    # Só os totais por grupo: a mesma tabela, na mesma ordem.
    summary = _two_levels(source_id, "hr")
    summary["layout"]["body"][1]["summary"] = True
    expected = (await preview(client, token, summary))["body"][1]
    summary = _two_levels(other, schema)
    summary["layout"]["body"][1]["summary"] = True
    got = (await preview(client, token, summary))["body"][1]
    assert _outline(got["items"]) == _outline(expected["items"])
    assert [r["cells"][1]["text"] for r in got["items"]] == [
        r["cells"][1]["text"] for r in expected["items"]
    ]


# --- Gráficos -------------------------------------------------------------------------------------


def chart(**extra: Any) -> dict[str, Any]:
    return {"type": "chart", "dataset": "colaboradores", "value": "quantidade", **extra}


async def test_chart_one_point_per_group(client: AsyncClient, token: str, source_id: str) -> None:
    """Um ponto por departamento com a quantidade (das consultas de totais), na ordem pedida, e
    o desenho em SVG pronto para a tela e o PDF."""
    document = example(source_id)
    document["layout"]["body"][1]["summary"] = True
    expected = {
        row["cells"][0]["text"]: row["cells"][1]["text"]
        for row in (await preview(client, token, document))["body"][1]["items"]
    }
    document["layout"]["body"].append(chart(kind="bar", title="Pessoas por departamento"))
    document["layout"]["body"].append(chart(kind="pie", order="value_desc", top=3))
    body = (await preview(client, token, document))["body"]
    bars, pie = body[-2], body[-1]
    assert bars["type"] == "chart"
    assert (bars["group_label"], bars["value_label"], bars["format"]) == (
        "Nome do departamento",
        "Colaboradores",
        "integer",
    )
    assert {p["label"]: p["text"] for p in bars["points"]} == expected
    labels = [p["label"] for p in bars["points"]]
    assert labels == sorted(labels)
    assert bars["svg"].startswith("<svg") and "Pessoas por departamento" in bars["svg"]
    assert all(label.replace("&", "&amp;") in bars["svg"] for label in labels)
    values = [p["value"] for p in pie["points"]]
    assert len(values) == 3 and values == sorted(values, reverse=True)
    assert values[0] == max(int(v.replace(".", "")) for v in expected.values())


async def test_chart_needs_a_group_total(client: AsyncClient, token: str, source_id: str) -> None:
    document = example(source_id)
    document["layout"]["body"].append(chart(value="nome"))
    document["layout"]["header"].append(chart())
    flat = example(source_id)
    flat["data"]["datasets"][0]["group_by"] = []
    flat["layout"]["body"][1]["group_subtotals"] = []
    flat["layout"]["body"].append(chart())
    messages = []
    for doc in (document, flat):
        response = await client.post(
            "/api/v1/reports/validate", json=doc, headers=auth_header(token)
        )
        messages += [error["message"] for error in response.json()["errors"]]
    assert "Tabelas de dados, fichas e gráficos ficam no corpo do relatório." in messages
    assert (
        "O valor do gráfico precisa ser um total por grupo (ex.: a quantidade em cada "
        "departamento)." in messages
    )
    assert any(m.startswith("O gráfico mostra os totais de cada grupo: agrupe") for m in messages)


def test_chart_drawing_escapes_and_groups_small_slices() -> None:
    from app.reports.charts import chart_svg
    from app.reports.rendered import ChartOut, ChartPointOut

    points = [
        ChartPointOut(label=f"<script>alert({i})</script>", value=float(i), text=str(i))
        for i in range(1, 4)
    ]
    for kind in ("bar", "column", "pie", "line"):
        svg = chart_svg(
            ChartOut(
                kind=kind,
                title="A & B",
                group_label="Grupo",
                value_label="Quantidade",
                format="integer",
                show_values=True,
                points=points,
                notice=None,
            )
        )
        assert "<script>" not in svg and "&lt;script&gt;" in svg
        assert "A &amp; B" in svg
    empty = chart_svg(
        ChartOut(
            kind="pie",
            title=None,
            group_label="Grupo",
            value_label="Quantidade",
            format="integer",
            show_values=True,
            points=[],
            notice=None,
        )
    )
    assert "Nenhum dado para o gráfico." in empty
