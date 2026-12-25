"""Motor de consultas: documento → SQL seguro, rodando de verdade nos bancos."""

import copy
import os
import unicodedata
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.core.config import Settings
from app.query_engine.compiler import MissingParameterError, compile_dataset
from app.query_engine.dialects import MONTHS, WEEKDAYS
from app.query_engine.execute import DatasetRows
from app.query_engine.plan import DatasetPlan
from app.query_engine.service import QueryService, render
from app.reports.definition import DATE_PATTERNS
from app.users.models import User
from tests.conftest import DemoEngine, UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example

SNAPSHOTS = Path(__file__).parent / "snapshots" / "query_engine"
DIALECTS = {
    "postgresql": "postgresql+psycopg",
    "mssql": "mssql+mssqlpython",
    "oracle": "oracle+oracledb",
    "mysql": "mysql+pymysql",
}


@pytest.fixture
async def admin(make_user: UserFactory) -> User:
    return await make_user(role="admin")


@pytest.fixture
async def token(client: AsyncClient, admin: User) -> str:
    return await login(client, admin.email)


@pytest.fixture
async def source_id(client: AsyncClient, token: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, token, hr_demo)
    await discover(client, token, source, ["hr"])
    return source


@pytest.fixture
def service(session: AsyncSession, settings: Settings, admin: User) -> QueryService:
    return QueryService(session, settings, admin, ClientInfo())


async def plan_of(service: QueryService, document: dict[str, Any]) -> DatasetPlan:
    return (await service.plans(document))[0]


async def run(
    service: QueryService, document: dict[str, Any], values: dict[str, Any] | None = None
) -> DatasetRows:
    _, rows = await service.run(await plan_of(service, document), values or {})
    return rows


def simple(source_id: str, **dataset: Any) -> dict[str, Any]:
    """Relatório mínimo sobre colaboradores: id, nome e o que vier em `dataset`."""
    document = example(source_id)
    document["data"]["parameters"] = dataset.pop("parameters", [])
    base = document["data"]["datasets"][0]
    base.update(
        joins=[],
        calculated=[],
        filter=None,
        sort=[],
        group_by=[],
        aggregates=[],
        limit=50_000,
        fields=[
            {"key": "id", "ref": {"table": "root", "column": "id"}},
            {"key": "nome", "ref": {"table": "root", "column": "full_name"}},
            {"key": "situacao", "ref": {"table": "root", "column": "status"}},
            {"key": "salario", "ref": {"table": "root", "column": "salary"}},
            {"key": "admissao", "ref": {"table": "root", "column": "admission_date"}},
            {"key": "gestor", "ref": {"table": "root", "column": "manager_id"}},
        ],
    )
    base.update(dataset)
    document["layout"] = {
        "body": [
            {
                "type": "data_table",
                "dataset": "colaboradores",
                "columns": [{"key": field["key"]} for field in base["fields"]],
            }
        ]
    }
    return document


def condition(column: str, operator: str, value: Any = None, param: Any = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "type": "condition",
        "field": {"table": "root", "column": column},
        "operator": operator,
    }
    if value is not None:
        item["value"] = value
    if param is not None:
        item["param"] = param
    return item


def where(*items: dict[str, Any], op: str = "and") -> dict[str, Any]:
    return {"type": "group", "op": op, "items": list(items)}


def full_years(start: date, end: date) -> int:
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def plus_years(start: date, years: int) -> date:
    """A data `years` anos depois; 29/02 num ano sem 29/02 vira 28/02."""
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        return start.replace(year=start.year + years, day=28)


EMAIL = {"value": "ana.souza@empresa.com.br"}


def plain(text: str) -> str:
    """Sem acentos (“João” → “Joao”)."""
    decomposed = unicodedata.normalize("NFD", text)
    return unicodedata.normalize(
        "NFC", "".join(char for char in decomposed if not unicodedata.combining(char))
    )


def plus_months(start: date, months: int) -> date:
    """A data `months` meses depois; mês mais curto: o último dia dele."""
    year, index = divmod(start.month - 1 + months, 12)
    year, month = start.year + year, index + 1
    return start.replace(year=year, month=month, day=min(start.day, monthrange(year, month)[1]))


def full_months(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)


def next_birthday(start: date, today: date) -> date:
    passed = (start.month, start.day) < (today.month, today.day)
    return plus_years(start, today.year - start.year + passed)


def in_words(start: date, end: date) -> str | None:
    """O que `interval_text` escreve: “1 ano, 2 meses e 3 dias”."""
    if end < start:
        return None
    months = full_months(start, end)
    days = (end - plus_months(start, months)).days
    parts = [
        f"{count} {one if count == 1 else many}"
        for count, one, many in (
            (months // 12, "ano", "anos"),
            (months % 12, "mês", "meses"),
            (days, "dia", "dias"),
        )
        if count
    ]
    if not parts:
        return "0 dias"
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1]


# --- O relatório de exemplo no PostgreSQL --------------------------------------------------------


def alphabetical(text: str) -> str:
    """Chave de ordem alfabética brasileira: sem acentos e sem diferença de maiúsculas."""
    plain = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in plain if not unicodedata.combining(char))


async def test_example_report_on_postgres(service: QueryService, source_id: str) -> None:
    compiled, result = await service.run(await plan_of(service, example(source_id)), {})
    keys = [column.key for column in compiled.columns]
    assert keys == [
        "matricula",
        "nome",
        "departamento",
        "cargo",
        "gestor",
        "admissao",
        "salario",
        "anos_casa",
    ]
    rows = [dict(zip(keys, row, strict=True)) for row in result.rows]
    assert len(rows) == 501 and result.truncated is False  # ativos
    # Sem gestor continua aparecendo, com o gestor em branco.
    assert sum(1 for row in rows if row["gestor"] is None) == 2
    # Grupos saem juntos, em ordem alfabética de departamento e depois de nome (“Fábio” antes
    # de “Fernanda”).
    order = [(row["departamento"], row["nome"]) for row in rows]
    assert order == sorted(order, key=lambda pair: tuple(map(alphabetical, pair)))
    today = date.today()
    assert all(row["anos_casa"] == full_years(row["admissao"], today) for row in rows)
    assert isinstance(rows[0]["salario"], Decimal) and isinstance(rows[0]["admissao"], date)

    assert result.report_totals == (501, Decimal("2696711.16"))
    assert result.total_rows == 501
    [by_level] = result.group_totals  # um nível de agrupamento
    by_department = {group[0]: group[1:] for group in by_level}
    assert sum(count for count, _ in by_department.values()) == 501
    first = rows[0]["departamento"]
    in_first = [row for row in rows if row["departamento"] == first]
    assert by_department[first] == (len(in_first), sum(row["salario"] for row in in_first))


async def test_totals_count_everything_even_when_rows_are_cut(
    service: QueryService, source_id: str
) -> None:
    document = example(source_id)
    document["data"]["datasets"][0]["limit"] = 10
    result = await run(service, document)
    assert (len(result.rows), result.truncated, result.total_rows) == (10, True, 501)
    assert result.report_totals == (501, Decimal("2696711.16"))


# --- Filtros ----------------------------------------------------------------------------------


@pytest.fixture
async def everyone(service: QueryService, source_id: str) -> list[dict[str, Any]]:
    result = await run(service, simple(source_id))
    keys = ["id", "nome", "situacao", "salario", "admissao", "gestor"]
    return [dict(zip(keys, row, strict=True)) for row in result.rows]


async def ids(service: QueryService, source_id: str, flt: dict[str, Any], **extra: Any) -> set[int]:
    values = extra.pop("values", None)
    result = await run(service, simple(source_id, filter=flt, **extra), values)
    return {row[0] for row in result.rows}


def matching(rows: list[dict[str, Any]], test: Any) -> set[int]:
    return {row["id"] for row in rows if test(row)}


async def test_every_operator(
    service: QueryService, source_id: str, everyone: list[dict[str, Any]]
) -> None:
    assert len(everyone) == 600
    cases: list[tuple[dict[str, Any], Any]] = [
        (condition("status", "equals", "ACTIVE"), lambda r: r["situacao"] == "ACTIVE"),
        (condition("status", "not_equals", "ACTIVE"), lambda r: r["situacao"] != "ACTIVE"),
        (condition("salary", "greater_than", 5000), lambda r: r["salario"] > 5000),
        (condition("salary", "less_or_equal", 3000.5), lambda r: r["salario"] <= Decimal("3000.5")),
        (
            condition("salary", "between", [3000, 5000]),
            lambda r: 3000 <= r["salario"] <= 5000,
        ),
        (
            condition("admission_date", "greater_or_equal", "2020-01-01"),
            lambda r: r["admissao"] >= date(2020, 1, 1),
        ),
        (
            condition("status", "in_list", ["ON_LEAVE", "TERMINATED"]),
            lambda r: r["situacao"] in {"ON_LEAVE", "TERMINATED"},
        ),
        (condition("manager_id", "is_empty"), lambda r: r["gestor"] is None),
        (condition("manager_id", "is_not_empty"), lambda r: r["gestor"] is not None),
        # Ignora maiúsculas.
        (condition("full_name", "contains", "SILVA"), lambda r: "silva" in r["nome"].lower()),
        (
            condition("full_name", "starts_with", "ana"),
            lambda r: r["nome"].lower().startswith("ana"),
        ),
        (condition("full_name", "ends_with", "OS"), lambda r: r["nome"].lower().endswith("os")),
    ]
    for flt, test in cases:
        expected = matching(everyone, test)
        assert expected, flt  # o caso testa algo de verdade
        assert await ids(service, source_id, where(flt)) == expected, flt

    either = where(
        condition("status", "equals", "ON_LEAVE"),
        where(condition("salary", "greater_than", 9000), condition("manager_id", "is_empty")),
        op="or",
    )
    expected = matching(
        everyone,
        lambda r: r["situacao"] == "ON_LEAVE" or (r["salario"] > 9000 and r["gestor"] is None),
    )
    assert await ids(service, source_id, either) == expected


async def test_parameters(
    service: QueryService, source_id: str, everyone: list[dict[str, Any]]
) -> None:
    parameters = [
        {"key": "desde", "label": "Desde", "type": "date", "required": False},
        {"key": "ate", "label": "Até", "type": "date", "required": False},
        {"key": "situacoes", "label": "Situações", "type": "text", "multiple": True},
    ]
    flt = where(
        condition("admission_date", "between", param=["desde", "ate"]),
        condition("status", "in_list", param="situacoes"),
    )
    start, end = date(2018, 1, 1), date(2021, 12, 31)

    got = await ids(
        service,
        source_id,
        flt,
        parameters=parameters,
        values={"desde": start, "ate": end, "situacoes": ["ACTIVE"]},
    )
    assert got == matching(
        everyone, lambda r: start <= r["admissao"] <= end and r["situacao"] == "ACTIVE"
    )

    # Só a data inicial: vira "a partir de". Sem datas: a condição some.
    got = await ids(
        service,
        source_id,
        flt,
        parameters=parameters,
        values={"desde": start, "situacoes": ["ACTIVE"]},
    )
    assert got == matching(everyone, lambda r: r["admissao"] >= start and r["situacao"] == "ACTIVE")
    got = await ids(
        service, source_id, flt, parameters=parameters, values={"situacoes": ["ACTIVE"]}
    )
    assert got == matching(everyone, lambda r: r["situacao"] == "ACTIVE")

    with pytest.raises(MissingParameterError) as missing:
        await ids(service, source_id, flt, parameters=parameters, values={})
    assert missing.value.key == "situacoes"


async def test_values_never_become_sql(
    service: QueryService, source_id: str, everyone: list[dict[str, Any]]
) -> None:
    attacks = [
        "'; DROP TABLE hr.employees; --",
        "' OR '1'='1",
        "%",
        "_",
        "!",
        "\\",
        "[a-z]",
    ]
    for attack in attacks:
        flt = where(condition("full_name", "contains", attack))
        assert await ids(service, source_id, flt) == set(), attack
        plan = await plan_of(service, simple(source_id, filter=flt))
        sql, params = render(compile_dataset(plan, "postgresql", {}).detail, _dialect("postgresql"))
        if len(attack) > 3:  # curtos (%, _) aparecem na sintaxe dos marcadores do driver
            assert attack not in sql
        assert any(attack.lower() in str(value) for _, value in params)
    equals = where(condition("status", "equals", "ACTIVE' OR '1'='1"))
    assert await ids(service, source_id, equals) == set()
    assert len(everyone) == 600  # a tabela continua lá


# --- Cálculos ---------------------------------------------------------------------------------


async def test_calculations(service: QueryService, source_id: str) -> None:
    field = {"field": {"table": "root", "column": "salary"}}
    name = {"field": {"table": "root", "column": "full_name"}}
    admission = {"field": {"table": "root", "column": "admission_date"}}
    status = {"field": {"table": "root", "column": "status"}}
    calculated = [
        ("dobro", {"fn": "multiply", "args": [field, {"value": 2}]}),
        ("por_zero", {"fn": "divide", "args": [field, {"value": 0}]}),
        (
            "terco",
            {
                "fn": "round",
                "args": [{"fn": "divide", "args": [field, {"value": 3}]}, {"value": 2}],
            },
        ),
        (
            "rotulo",
            {"fn": "concat", "args": [{"fn": "upper", "args": [name]}, {"value": " - "}, status]},
        ),
        (
            "limpo",
            {
                "fn": "trim",
                "args": [{"fn": "concat", "args": [{"value": "  "}, name, {"value": " "}]}],
            },
        ),
        ("ano", {"fn": "year", "args": [admission]}),
        ("mes", {"fn": "month", "args": [admission]}),
        ("dias", {"fn": "days_between", "args": [admission, {"value": "2030-01-01"}]}),
        ("meses", {"fn": "months_between", "args": [admission, {"value": "2030-01-01"}]}),
        ("anos_ate", {"fn": "years_between", "args": [{"value": "2030-01-01"}, admission]}),
        ("hoje", {"fn": "today"}),
        ("dia", {"fn": "day", "args": [admission]}),
        # Aniversário de admissão neste ano e o próximo (com os anos completos + 1).
        (
            "aniversario",
            {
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
        ),
        ("bissexto", {"fn": "add_years", "args": [{"value": "2024-02-29"}, {"value": 1}]}),
        ("fim_fev", {"fn": "add_years", "args": [{"value": "2023-02-28"}, {"value": 1}]}),
        ("antes", {"fn": "add_years", "args": [admission, {"value": -2}]}),
        ("mes_depois", {"fn": "add_months", "args": [admission, {"value": 1}]}),
        ("fim_jan", {"fn": "add_months", "args": [{"value": "2024-01-31"}, {"value": 1}]}),
        ("fev_mar", {"fn": "add_months", "args": [{"value": "2023-02-28"}, {"value": 1}]}),
        ("volta", {"fn": "add_months", "args": [admission, {"value": -14}]}),
        # Quanto falta para o aniversário, por extenso (“8 meses e 15 dias”), e o tempo de casa.
        ("proximo", {"fn": "next_anniversary", "args": [admission]}),
        (
            "falta",
            {
                "fn": "interval_text",
                "args": [{"fn": "today"}, {"fn": "next_anniversary", "args": [admission]}],
            },
        ),
        ("de_casa", {"fn": "interval_text", "args": [admission, {"value": "2030-01-31"}]}),
        ("ao_contrario", {"fn": "interval_text", "args": [{"value": "2030-01-31"}, admission]}),
        (
            "anos_txt",
            {
                "fn": "concat",
                "args": [
                    {"fn": "years_between", "args": [admission, {"value": "2030-01-01"}]},
                    {"value": " anos"},
                ],
            },
        ),
        # Datas e textos escritos (entrega C.1).
        ("experiencia", {"fn": "add_days", "args": [admission, {"value": 90}]}),
        ("vespera", {"fn": "add_days", "args": [admission, {"value": -1}]}),
        ("semana", {"fn": "weekday_name", "args": [admission]}),
        ("nome_mes", {"fn": "month_name", "args": [admission]}),
        *(
            (f"data{index}", {"fn": "format_date", "args": [admission, {"value": pattern}]})
            for index, pattern in enumerate(DATE_PATTERNS)
        ),
        ("primeiro", {"fn": "first_word", "args": [name]}),
        ("ultimo", {"fn": "last_word", "args": [name]}),
        ("usuario", {"fn": "text_before", "args": [EMAIL, {"value": "@"}]}),
        ("dominio", {"fn": "text_after", "args": [EMAIL, {"value": "@"}]}),
        ("sem_arroba", {"fn": "text_after", "args": [name, {"value": "@"}]}),
        ("sem_acento", {"fn": "remove_accents", "args": [name]}),
        ("trocado", {"fn": "replace", "args": [name, {"value": " "}, {"value": "_"}]}),
        # Condições, números e textos (a “fórmula livre”).
        (
            "faixa",
            {
                "fn": "if",
                "args": [
                    {"fn": "gt", "args": [field, {"value": 5000}]},
                    {"value": "Alto"},
                    {
                        "fn": "if",
                        "args": [
                            {
                                "fn": "and",
                                "args": [
                                    {"fn": "ge", "args": [field, {"value": 3000}]},
                                    {"fn": "ne", "args": [status, {"value": "TERMINATED"}]},
                                ],
                            },
                            {"value": "Médio"},
                            {"value": "Baixo"},
                        ],
                    },
                ],
            },
        ),
        (
            "sem_gestor",
            {
                "fn": "if",
                "args": [
                    {
                        "fn": "or",
                        "args": [
                            {
                                "fn": "is_empty",
                                "args": [{"field": {"table": "root", "column": "manager_id"}}],
                            },
                            {"fn": "not", "args": [{"fn": "lt", "args": [admission, admission]}]},
                        ],
                    },
                    {"value": 1},
                    {"value": 0.5},
                ],
            },
        ),
        (
            "distancia",
            {"fn": "abs", "args": [{"fn": "subtract", "args": [field, {"value": 4000}]}]},
        ),
        ("inicio", {"fn": "left", "args": [name, {"value": 3}]}),
        ("fim", {"fn": "right", "args": [name, {"value": 200}]}),
        ("letras", {"fn": "length", "args": [name]}),
        (
            "com_gestor",
            {
                "fn": "coalesce",
                "args": [{"field": {"table": "root", "column": "manager_id"}}, {"value": 0}],
            },
        ),
    ]
    document = simple(
        source_id,
        calculated=[{"key": key, "expr": expr} for key, expr in calculated],
        filter=where(condition("id", "less_or_equal", 40)),
    )
    result = await run(service, document)
    keys = [
        "id",
        "nome",
        "situacao",
        "salario",
        "admissao",
        "gestor",
        *(key for key, _ in calculated),
    ]
    target = date(2030, 1, 1)
    for raw in result.rows:
        row = dict(zip(keys, raw, strict=True))
        salary, admitted = row["salario"], row["admissao"]
        assert row["dobro"] == salary * 2
        assert row["por_zero"] is None  # divisão por zero dá vazio
        assert row["terco"] == round(salary / 3, 2)
        assert row["rotulo"] == f"{row['nome'].upper()} - {row['situacao']}"
        assert row["limpo"] == row["nome"]
        assert (row["ano"], row["mes"]) == (admitted.year, admitted.month)
        assert row["dias"] == (target - admitted).days
        months = (target.year - admitted.year) * 12 + target.month - admitted.month
        assert row["meses"] == months - (target.day < admitted.day)
        assert row["anos_ate"] == -full_years(admitted, target)  # de 2030 para trás: negativo
        assert row["hoje"] == date.today()
        assert row["dia"] == admitted.day
        assert row["aniversario"] == plus_years(admitted, date.today().year - admitted.year)
        assert row["bissexto"] == date(2025, 2, 28)  # 29/02 sem 29/02 no ano: 28/02
        assert row["fim_fev"] == date(2024, 2, 28)  # 28/02 continua 28/02 no bissexto
        assert row["antes"] == plus_years(admitted, -2)
        assert row["mes_depois"] == plus_months(admitted, 1)
        assert (row["fim_jan"], row["fev_mar"]) == (date(2024, 2, 29), date(2023, 3, 28))
        assert row["volta"] == plus_months(admitted, -14)
        assert row["experiencia"] == admitted + timedelta(days=90)
        assert row["vespera"] == admitted - timedelta(days=1)
        assert row["semana"] == WEEKDAYS[admitted.weekday()]
        assert row["nome_mes"] == MONTHS[admitted.month - 1]
        written = [row[f"data{index}"] for index in range(len(DATE_PATTERNS))]
        month = MONTHS[admitted.month - 1].lower()
        assert written == [
            admitted.strftime("%d/%m"),
            admitted.strftime("%m/%Y"),
            admitted.strftime("%d/%m/%Y"),
            f"{month} de {admitted.year}",
            f"{admitted.day} de {month}",
            f"{admitted.day} de {month} de {admitted.year}",
            admitted.strftime("%Y-%m"),
        ]
        words = row["nome"].split()
        assert (row["primeiro"], row["ultimo"]) == (words[0], words[-1])
        assert (row["usuario"], row["dominio"]) == ("ana.souza", "empresa.com.br")
        assert row["sem_arroba"] is None
        assert row["sem_acento"] == plain(row["nome"])
        assert row["trocado"] == row["nome"].replace(" ", "_")
        assert row["proximo"] == next_birthday(admitted, date.today())
        assert row["falta"] == in_words(date.today(), next_birthday(admitted, date.today()))
        assert row["de_casa"] == in_words(admitted, date(2030, 1, 31))
        assert row["ao_contrario"] is None
        assert row["anos_txt"] == f"{full_years(admitted, date(2030, 1, 1))} anos"
        expected_band = (
            "Alto"
            if salary > 5000
            else "Médio"
            if salary >= 3000 and row["situacao"] != "TERMINATED"
            else "Baixo"
        )
        assert row["faixa"] == expected_band
        assert row["sem_gestor"] == 1  # “não (admissão < admissão)” vale sempre
        assert row["distancia"] == abs(salary - 4000)
        assert (row["inicio"], row["fim"]) == (row["nome"][:3], row["nome"])
        assert row["letras"] == len(row["nome"])
        assert row["com_gestor"] == (row["gestor"] or 0)


async def test_relative_dates_in_filters(
    service: QueryService, source_id: str, everyone: list[dict[str, Any]]
) -> None:
    """“Admitidos nos últimos 3.000 dias”, “no ano passado”, “até o fim do mês anterior”: a data
    acompanha o dia em que o relatório roda (Brasília)."""
    from app.reports.parameters import local_today

    today = local_today()
    cases: list[tuple[dict[str, Any], Any]] = [
        (
            condition("admission_date", "greater_or_equal", {"relative": "today", "days": -3000}),
            lambda r: r["admissao"] >= today - timedelta(days=3000),
        ),
        (
            condition(
                "admission_date",
                "between",
                [{"relative": "previous_year_start"}, {"relative": "previous_year_end"}],
            ),
            lambda r: r["admissao"].year == today.year - 1,
        ),
        (
            condition("admission_date", "less_or_equal", {"relative": "previous_month_end"}),
            lambda r: r["admissao"] < today.replace(day=1),
        ),
    ]
    for flt, test in cases:
        expected = matching(everyone, test)
        assert expected, flt
        assert await ids(service, source_id, where(flt)) == expected, flt


ADMITTED = {"field": {"table": "root", "column": "admission_date"}}
# Cálculos que dependem de hoje, para filtrar por eles (entrega C.2).
BY_TODAY = [
    {
        "key": "dias_aniv",
        "expr": {
            "fn": "days_between",
            "args": [{"fn": "today"}, {"fn": "next_anniversary", "args": [ADMITTED]}],
        },
    },
    {
        "key": "este_mes",
        "expr": {
            "fn": "if",
            "args": [
                {
                    "fn": "eq",
                    "args": [
                        {"fn": "month", "args": [ADMITTED]},
                        {"fn": "month", "args": [{"fn": "today"}]},
                    ],
                },
                {"value": "Sim"},
                {"value": "Não"},
            ],
        },
    },
    {
        "key": "anos_no_ano",
        "expr": {
            "fn": "subtract",
            "args": [{"fn": "year", "args": [{"fn": "today"}]}, {"fn": "year", "args": [ADMITTED]}],
        },
    },
]


def by_calc(key: str, operator: str, value: Any) -> dict[str, Any]:
    return {"type": "condition", "calc": key, "operator": operator, "value": value}


CALC_FILTERS = [
    by_calc("dias_aniv", "less_or_equal", 30),
    by_calc("este_mes", "equals", "Sim"),
    by_calc("anos_no_ano", "in_list", [5, 10, 15]),
]


async def test_filter_on_a_calculation(
    service: QueryService, source_id: str, everyone: list[dict[str, Any]]
) -> None:
    """Aniversário de admissão nos próximos 30 dias, neste mês, e quem completa 5, 10 ou 15 anos
    de casa este ano: o filtro usa a mesma conta da coluna (com hoje), e o cálculo nem precisa
    aparecer."""
    today = date.today()

    def next_one(row: dict[str, Any]) -> date:
        return next_birthday(row["admissao"], today)

    expected = [
        matching(everyone, lambda r: (next_one(r) - today).days <= 30),
        matching(everyone, lambda r: r["admissao"].month == today.month),
        matching(everyone, lambda r: today.year - r["admissao"].year in {5, 10, 15}),
    ]
    for flt, wanted in zip(CALC_FILTERS, expected, strict=True):
        got = await ids(service, source_id, where(flt), calculated=BY_TODAY)
        assert got == wanted, flt
        assert wanted, flt  # o banco fictício tem alguém em cada caso
    # Junto com um filtro comum, e perguntado ao rodar.
    asked = {
        "type": "condition",
        "calc": "dias_aniv",
        "operator": "less_or_equal",
        "param": "dias",
    }
    parameters = [{"key": "dias", "label": "Dias", "type": "integer"}]
    both = where(asked, condition("status", "equals", "ACTIVE"))
    got = await ids(
        service, source_id, both, calculated=BY_TODAY, parameters=parameters, values={"dias": 30}
    )
    assert got == expected[0] & matching(everyone, lambda r: r["situacao"] == "ACTIVE")


WORDS = [
    ("2024-01-10", "2024-01-10", "0 dias"),
    ("2024-01-10", "2024-01-11", "1 dia"),
    ("2024-01-10", "2024-02-10", "1 mês"),
    ("2024-01-10", "2025-01-10", "1 ano"),
    ("2024-01-10", "2025-02-11", "1 ano, 1 mês e 1 dia"),
    ("2024-01-10", "2026-01-25", "2 anos e 15 dias"),
    ("2024-01-10", "2034-11-10", "10 anos e 10 meses"),
    ("2024-01-10", "2024-11-20", "10 meses e 10 dias"),
    ("2024-01-31", "2024-03-01", "1 mês e 1 dia"),  # 31/01 + 1 mês = 29/02
    ("2024-03-15", "2024-03-14", None),  # a segunda antes da primeira: vazio
]


async def test_interval_in_words(service: QueryService, source_id: str) -> None:
    calculated = [
        {"key": f"t{index}", "expr": {"fn": "interval_text", "args": [{"value": a}, {"value": b}]}}
        for index, (a, b, _) in enumerate(WORDS)
    ]
    document = simple(source_id, calculated=calculated, filter=where(condition("id", "equals", 1)))
    [row] = (await run(service, document)).rows
    assert list(row[-len(WORDS) :]) == [expected for _, _, expected in WORDS]
    for a, b, expected in WORDS:
        assert in_words(date.fromisoformat(a), date.fromisoformat(b)) == expected


# --- SQL por banco (guardado e comparado) --------------------------------------------------------


def _dialect(name: str) -> Any:
    return make_url(f"{DIALECTS[name]}://").get_dialect()()


@pytest.mark.parametrize("name", list(DIALECTS))
async def test_generated_sql_per_database(service: QueryService, source_id: str, name: str) -> None:
    """Mudou o SQL de propósito? Rode com RELATAI_UPDATE_SNAPSHOTS=1 e revise o diff."""
    compiled = compile_dataset(await plan_of(service, example(source_id)), name, None)
    parts = []
    statements = [
        ("detail", compiled.detail),
        *((f"group_totals_{i}", q) for i, q in enumerate(compiled.group_totals, start=1)),
        ("report_totals", compiled.report_totals),
    ]
    for kind, statement in statements:
        sql, params = render(statement, _dialect(name))
        parts.append(f"-- {kind}\n{sql.strip()}\n-- params: {params}\n")
    text = "\n".join(parts)
    path = SNAPSHOTS / f"{name}.sql"
    if os.environ.get("RELATAI_UPDATE_SNAPSHOTS") == "1" or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert text == path.read_text()


# --- Rota do modo desenvolvedor ---------------------------------------------------------------


async def test_sql_route(
    client: AsyncClient, make_user: UserFactory, token: str, source_id: str
) -> None:
    response = await client.post(
        "/api/v1/reports/sql", json=example(source_id), headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    [dataset] = response.json()
    assert (dataset["dataset"], dataset["dialect"]) == ("colaboradores", "postgresql")
    assert [query["kind"] for query in dataset["queries"]] == [
        "detail",
        "group_totals_1",
        "report_totals",
    ]
    detail = dataset["queries"][0]
    assert "LEFT OUTER JOIN hr.departments" in detail["sql"]
    assert {"name": "p_admitidos_desde", "value": None} in detail["params"]
    assert {"name": "param_1", "value": "ACTIVE"} in detail["params"]

    broken = copy.deepcopy(example(source_id))
    broken["data"]["datasets"][0]["fields"][0]["ref"]["column"] = "apelido"
    response = await client.post("/api/v1/reports/sql", json=broken, headers=auth_header(token))
    assert response.status_code == 422
    assert response.json()["error"]["details"] == [
        {
            "path": "data.datasets[0].fields[0].ref.column",
            "message": "O campo apelido não existe em Colaboradores.",
        }
    ]

    analyst = await login(client, (await make_user(role="analyst")).email)
    response = await client.post(
        "/api/v1/reports/sql", json=example(source_id), headers=auth_header(analyst)
    )
    assert response.status_code == 403


# --- Os outros bancos: mesmo relatório, mesmo resultado --------------------------------------


def _normalized(rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    def value(item: Any) -> Any:
        if isinstance(item, Decimal):
            return item.normalize()
        if hasattr(item, "date") and callable(item.date):  # datetime do Oracle
            return item.date()
        return item

    return sorted((tuple(value(item) for item in row) for row in rows), key=repr)


async def test_same_report_same_result_in_every_database(
    client: AsyncClient,
    session: AsyncSession,
    settings: Settings,
    admin: User,
    token: str,
    source_id: str,
    demo_engine: DemoEngine,
) -> None:
    service = QueryService(session, settings, admin, ClientInfo())
    expected = await run(service, example(source_id))

    other = await create_source(client, token, demo_engine.connection())
    schemas = await client.get(f"/api/v1/datasources/{other}/schemas", headers=auth_header(token))
    [schema] = [s["name"] for s in schemas.json() if s["tables"] == 4]
    await discover(client, token, other, [schema])
    document = example(other)
    base = document["data"]["datasets"][0]
    for ref in [base["root"], *(join["table"] for join in base["joins"])]:
        ref["schema"] = schema
    got = await run(service, document)

    assert len(got.rows) == len(expected.rows) == 501
    assert _normalized(got.rows) == _normalized(expected.rows)
    assert [_normalized(level) for level in got.group_totals] == [
        _normalized(level) for level in expected.group_totals
    ]
    assert got.total_rows == expected.total_rows
    assert _normalized([got.report_totals or ()]) == _normalized([expected.report_totals or ()])


async def _other_source(
    client: AsyncClient, token: str, demo_engine: DemoEngine
) -> tuple[str, str]:
    other = await create_source(client, token, demo_engine.connection())
    schemas = await client.get(f"/api/v1/datasources/{other}/schemas", headers=auth_header(token))
    [schema] = [s["name"] for s in schemas.json() if s["tables"] == 4]
    await discover(client, token, other, [schema])
    return other, schema


def _on(document: dict[str, Any], schema: str) -> dict[str, Any]:
    base = document["data"]["datasets"][0]
    for ref in [base["root"], *(join["table"] for join in base["joins"])]:
        ref["schema"] = schema
    return document


FILTERS = [
    condition("status", "not_equals", "ACTIVE"),
    condition("admission_date", "greater_or_equal", {"relative": "today", "days": -3000}),
    condition(
        "admission_date",
        "between",
        [{"relative": "previous_year_start", "days": -365}, {"relative": "year_end"}],
    ),
    condition("salary", "between", [3000, 5000]),
    condition("admission_date", "greater_or_equal", "2020-01-01"),
    condition("status", "in_list", ["ON_LEAVE", "TERMINATED"]),
    condition("manager_id", "is_empty"),
    condition("full_name", "contains", "SILVA"),
    condition("full_name", "starts_with", "ana"),
    condition("full_name", "ends_with", "OS"),
    # Nenhum destes pode achar nada nem dar erro, em banco nenhum.
    condition("full_name", "contains", "'; DROP TABLE employees; --"),
    condition("full_name", "contains", "%"),
    condition("full_name", "contains", "_"),
    condition("full_name", "contains", "[a-z]"),
    condition("full_name", "contains", "!"),
    condition("full_name", "contains", "\\"),
]

CALCULATED = [
    {
        "key": "terco",
        "expr": {
            "fn": "round",
            "args": [
                {
                    "fn": "divide",
                    "args": [{"field": {"table": "root", "column": "salary"}}, {"value": 3}],
                },
                {"value": 2},
            ],
        },
    },
    {
        "key": "por_zero",
        "expr": {
            "fn": "divide",
            "args": [{"field": {"table": "root", "column": "salary"}}, {"value": 0}],
        },
    },
    {
        "key": "rotulo",
        "expr": {
            "fn": "concat",
            "args": [
                {"fn": "upper", "args": [{"field": {"table": "root", "column": "full_name"}}]},
                {"value": " - "},
                {"fn": "trim", "args": [{"field": {"table": "root", "column": "status"}}]},
            ],
        },
    },
    {
        "key": "dias",
        "expr": {
            "fn": "days_between",
            "args": [
                {"field": {"table": "root", "column": "admission_date"}},
                {"value": "2030-01-01"},
            ],
        },
    },
    {
        "key": "meses",
        "expr": {
            "fn": "months_between",
            "args": [
                {"field": {"table": "root", "column": "admission_date"}},
                {"value": "2030-01-31"},
            ],
        },
    },
    {
        "key": "anos",
        "expr": {
            "fn": "years_between",
            "args": [{"field": {"table": "root", "column": "birth_date"}}, {"fn": "today"}],
        },
    },
    {
        "key": "mes",
        "expr": {"fn": "month", "args": [{"field": {"table": "root", "column": "admission_date"}}]},
    },
    {
        "key": "dia",
        "expr": {"fn": "day", "args": [{"field": {"table": "root", "column": "admission_date"}}]},
    },
    {
        "key": "aniversario",
        "expr": {
            "fn": "add_years",
            "args": [
                {"field": {"table": "root", "column": "admission_date"}},
                {
                    "fn": "add",
                    "args": [
                        {
                            "fn": "years_between",
                            "args": [
                                {"field": {"table": "root", "column": "admission_date"}},
                                {"fn": "today"},
                            ],
                        },
                        {"value": 1},
                    ],
                },
            ],
        },
    },
    {
        "key": "faixa",
        "expr": {
            "fn": "if",
            "args": [
                {
                    "fn": "and",
                    "args": [
                        {
                            "fn": "ge",
                            "args": [
                                {"field": {"table": "root", "column": "salary"}},
                                {"value": 3000},
                            ],
                        },
                        {
                            "fn": "not",
                            "args": [
                                {
                                    "fn": "is_empty",
                                    "args": [{"field": {"table": "root", "column": "manager_id"}}],
                                }
                            ],
                        },
                    ],
                },
                {"value": "Com gestor e acima de 3 mil"},
                {"value": "Outros"},
            ],
        },
    },
    {
        "key": "distancia",
        "expr": {
            "fn": "abs",
            "args": [
                {
                    "fn": "subtract",
                    "args": [{"field": {"table": "root", "column": "salary"}}, {"value": 4000}],
                }
            ],
        },
    },
    {
        "key": "inicio",
        "expr": {
            "fn": "left",
            "args": [{"field": {"table": "root", "column": "full_name"}}, {"value": 4}],
        },
    },
    {
        "key": "fim",
        "expr": {
            "fn": "right",
            "args": [{"field": {"table": "root", "column": "full_name"}}, {"value": 300}],
        },
    },
    {
        "key": "letras",
        "expr": {"fn": "length", "args": [{"field": {"table": "root", "column": "full_name"}}]},
    },
    {
        "key": "bissexto",
        "expr": {"fn": "add_years", "args": [{"value": "2024-02-29"}, {"value": 1}]},
    },
    {
        "key": "fim_fev",
        "expr": {"fn": "add_years", "args": [{"value": "2023-02-28"}, {"value": 1}]},
    },
    {
        "key": "mes_depois",
        "expr": {
            "fn": "add_months",
            "args": [{"field": {"table": "root", "column": "admission_date"}}, {"value": 13}],
        },
    },
    {
        "key": "fim_jan",
        "expr": {"fn": "add_months", "args": [{"value": "2024-01-31"}, {"value": 1}]},
    },
    {
        "key": "fev_mar",
        "expr": {"fn": "add_months", "args": [{"value": "2023-02-28"}, {"value": 1}]},
    },
    {
        "key": "falta",
        "expr": {
            "fn": "interval_text",
            "args": [
                {"fn": "today"},
                {
                    "fn": "next_anniversary",
                    "args": [{"field": {"table": "root", "column": "birth_date"}}],
                },
            ],
        },
    },
    {
        "key": "de_casa",
        "expr": {
            "fn": "interval_text",
            "args": [
                {"field": {"table": "root", "column": "admission_date"}},
                {"value": "2030-01-31"},
            ],
        },
    },
    *(
        {"key": f"w{index}", "expr": {"fn": "interval_text", "args": [{"value": a}, {"value": b}]}}
        for index, (a, b, _) in enumerate(WORDS)
    ),
    {
        "key": "anos_txt",
        "expr": {
            "fn": "concat",
            "args": [
                {"value": "Há "},
                {
                    "fn": "years_between",
                    "args": [{"field": {"table": "root", "column": "birth_date"}}, {"fn": "today"}],
                },
                {"value": " anos"},
            ],
        },
    },
]


# Datas e textos escritos (entrega C.1); à parte: até 50 cálculos por conjunto.
_TEXT_CASES: list[tuple[str, str, list[dict[str, Any]]]] = [
    ("add_days", "admission_date", [{"value": 90}]),
    ("add_days", "birth_date", [{"value": -400}]),
    ("weekday_name", "admission_date", []),
    ("weekday_name", "birth_date", []),
    ("month_name", "birth_date", []),
    *(("format_date", "birth_date", [{"value": p}]) for p in DATE_PATTERNS),
    ("first_word", "full_name", []),
    ("last_word", "full_name", []),
    ("text_before", "full_name", [{"value": " "}]),
    ("text_after", "full_name", [{"value": " "}]),
    ("text_after", "full_name", [{"value": "@"}]),
    ("remove_accents", "full_name", []),
    # No SQL Server, “substituir” não diferencia maiúsculas: aqui, só espaço.
    ("replace", "full_name", [{"value": " "}, {"value": " - "}]),
]
CALCULATED_TEXT = [
    *(
        {
            "key": f"c1_{index}",
            "expr": {"fn": fn, "args": [{"field": {"table": "root", "column": column}}, *extra]},
        }
        for index, (fn, column, extra) in enumerate(_TEXT_CASES)
    ),
    {"key": "c1_dominio", "expr": {"fn": "text_after", "args": [EMAIL, {"value": "@"}]}},
]


async def test_filters_and_calculations_in_every_database(
    client: AsyncClient,
    service: QueryService,
    token: str,
    source_id: str,
    demo_engine: DemoEngine,
) -> None:
    other, schema = await _other_source(client, token, demo_engine)
    for flt in FILTERS:
        expected = await ids(service, source_id, where(flt))
        got = {
            row[0]
            for row in (await run(service, _on(simple(other, filter=where(flt)), schema))).rows
        }
        assert got == expected, (demo_engine.kind, flt)

    for flt in CALC_FILTERS:
        expected = await ids(service, source_id, where(flt), calculated=BY_TODAY)
        document = _on(simple(other, calculated=BY_TODAY, filter=where(flt)), schema)
        got = {row[0] for row in (await run(service, document)).rows}
        assert got == expected, (demo_engine.kind, flt)

    calc = where(condition("id", "less_or_equal", 60))
    for calculated in (CALCULATED, CALCULATED_TEXT):
        expected_rows = await run(service, simple(source_id, calculated=calculated, filter=calc))
        got_rows = await run(
            service, _on(simple(other, calculated=calculated, filter=calc), schema)
        )
        assert _normalized(got_rows.rows) == _normalized(expected_rows.rows)
