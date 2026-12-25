"""Parâmetros de execução: respostas conferidas, convertidas e completadas."""

import copy
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.core.config import Settings
from app.query_engine.service import QueryService
from app.reports.definition import ReportDefinition, relative_date
from app.reports.parameters import local_today, resolve_parameters
from app.users.models import User
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example

PARAMETERS = [
    {
        "key": "data_inicial",
        "label": "Data inicial",
        "type": "date",
        "default": {"relative": "month_start"},
    },
    {
        "key": "data_final",
        "label": "Data final",
        "type": "date",
        "default": {"relative": "month_end"},
    },
    {
        "key": "situacoes",
        "label": "Situações",
        "type": "text",
        "multiple": True,
        "default": ["ACTIVE"],
        "options": [
            {"value": "ACTIVE", "label": "Ativo"},
            {"value": "ON_LEAVE", "label": "Afastado"},
            {"value": "TERMINATED", "label": "Desligado"},
        ],
    },
    {"key": "salario_minimo", "label": "Salário mínimo", "type": "decimal", "required": False},
    {"key": "matricula", "label": "Matrícula", "type": "integer", "required": False},
]


def column(name: str) -> dict[str, str]:
    return {"table": "root", "column": name}


def with_parameters(source_id: str) -> dict[str, Any]:
    """O relatório de exemplo perguntando o período de admissão, as situações e o salário."""
    document = example(source_id)
    document["data"]["parameters"] = copy.deepcopy(PARAMETERS)
    document["data"]["datasets"][0]["filter"] = {
        "type": "group",
        "items": [
            {
                "type": "condition",
                "field": column("admission_date"),
                "operator": "between",
                "param": ["data_inicial", "data_final"],
            },
            {
                "type": "condition",
                "field": column("status"),
                "operator": "in_list",
                "param": "situacoes",
            },
            {
                "type": "condition",
                "field": column("salary"),
                "operator": "greater_or_equal",
                "param": "salario_minimo",
            },
            {
                "type": "condition",
                "field": column("registration_number"),
                "operator": "equals",
                "param": "matricula",
            },
        ],
    }
    return document


DEFINITION = ReportDefinition.model_validate(with_parameters(str(uuid.uuid4())))


def messages(resolved: Any) -> dict[str, str]:
    return {issue.path: issue.message for issue in resolved.errors}


# --- Datas relativas ----------------------------------------------------------------------------


def test_relative_dates_with_days() -> None:
    assert relative_date("today", date(2026, 10, 8), -90) == date(2026, 7, 10)
    assert relative_date("month_start", date(2026, 10, 8), -1) == date(2026, 9, 30)


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (
            date(2024, 2, 15),  # bissexto
            {
                "today": date(2024, 2, 15),
                "month_start": date(2024, 2, 1),
                "month_end": date(2024, 2, 29),
                "previous_month_start": date(2024, 1, 1),
                "previous_month_end": date(2024, 1, 31),
                "year_start": date(2024, 1, 1),
                "year_end": date(2024, 12, 31),
            },
        ),
        (
            date(2025, 1, 31),  # virada de ano para o mês anterior
            {
                "month_end": date(2025, 1, 31),
                "previous_month_start": date(2024, 12, 1),
                "previous_month_end": date(2024, 12, 31),
            },
        ),
        (
            date(2025, 3, 1),  # mês anterior é fevereiro comum
            {"previous_month_start": date(2025, 2, 1), "previous_month_end": date(2025, 2, 28)},
        ),
        (date(2025, 12, 31), {"month_end": date(2025, 12, 31), "year_end": date(2025, 12, 31)}),
        (
            date(2026, 10, 8),  # ano passado
            {"previous_year_start": date(2025, 1, 1), "previous_year_end": date(2025, 12, 31)},
        ),
    ],
)
def test_relative_dates(today: date, expected: dict[str, date]) -> None:
    for kind, day in expected.items():
        assert relative_date(kind, today) == day, kind


def test_today_is_in_brasilia() -> None:
    # 01/01 às 01h em UTC ainda é 31/12 em Brasília.
    assert local_today(datetime(2026, 1, 1, 1, 0, tzinfo=UTC)) == date(2025, 12, 31)
    assert local_today(datetime(2026, 1, 1, 4, 0, tzinfo=UTC)) == date(2026, 1, 1)


# --- Respostas ----------------------------------------------------------------------------------


def test_blank_answers_take_the_defaults() -> None:
    resolved = resolve_parameters(DEFINITION, {}, today=date(2024, 2, 15))
    assert resolved.errors == []
    assert resolved.values == {
        "data_inicial": date(2024, 2, 1),
        "data_final": date(2024, 2, 29),
        "situacoes": ["ACTIVE"],
        "salario_minimo": None,
        "matricula": None,
    }
    same = resolve_parameters(DEFINITION, {"data_inicial": "", "situacoes": []}, date(2024, 2, 15))
    assert same.values == resolved.values


def test_answers_are_converted() -> None:
    resolved = resolve_parameters(
        DEFINITION,
        {
            "data_inicial": "2020-01-01",
            "data_final": " 2020-12-31 ",
            "situacoes": ["ON_LEAVE", "ACTIVE", "ON_LEAVE"],
            "salario_minimo": "2500.50",
            "matricula": "1001",
        },
    )
    assert resolved.errors == []
    assert resolved.values == {
        "data_inicial": date(2020, 1, 1),
        "data_final": date(2020, 12, 31),
        "situacoes": ["ON_LEAVE", "ACTIVE"],  # repetidos saem
        "salario_minimo": Decimal("2500.50"),
        "matricula": 1001,
    }
    # Um valor só num parâmetro de vários vira lista.
    single = resolve_parameters(DEFINITION, {"situacoes": "TERMINATED"})
    assert single.values["situacoes"] == ["TERMINATED"]


def test_every_problem_at_once() -> None:
    resolved = resolve_parameters(
        DEFINITION,
        {
            "data_inicial": "31/02/2025",
            "data_final": "2025-02-30",
            "situacoes": ["ATIVO"],
            "salario_minimo": "1.234,56",
            "matricula": [1, 2],
            "setor": "RH",
        },
    )
    assert messages(resolved) == {
        "values.setor": "O relatório não tem a pergunta “setor”.",
        "values.data_inicial": (
            "Data inicial: o valor “31/02/2025” precisa ser uma data válida (AAAA-MM-DD)."
        ),
        "values.data_final": (
            "Data final: o valor “2025-02-30” precisa ser uma data válida (AAAA-MM-DD)."
        ),
        "values.situacoes": (
            "Situações: “ATIVO” não é uma das opções. Use: ACTIVE (Ativo), ON_LEAVE (Afastado), "
            "TERMINATED (Desligado)."
        ),
        "values.salario_minimo": (
            "Salário mínimo: o valor “1.234,56” precisa ser um número (com ponto nas casas "
            "decimais, ex.: 1234.56)."
        ),
        "values.matricula": "Matrícula: informe um valor só.",
    }


def test_required_and_consistency() -> None:
    document = with_parameters(str(uuid.uuid4()))
    for parameter in document["data"]["parameters"][:2]:
        del parameter["default"]
    definition = ReportDefinition.model_validate(document)
    assert messages(resolve_parameters(definition, {})) == {
        "values.data_inicial": "Informe “Data inicial”.",
        "values.data_final": "Informe “Data final”.",
    }
    reversed_dates = {"data_inicial": "2025-12-31", "data_final": "2025-01-01"}
    assert messages(resolve_parameters(definition, reversed_dates)) == {
        "values.data_inicial": "“Data inicial” não pode ser depois de “Data final”."
    }
    assert messages(resolve_parameters(definition, [1])) == {
        "values": "As respostas precisam ser um objeto."
    }


def test_datetime_periods_cover_the_whole_last_day() -> None:
    document = with_parameters(str(uuid.uuid4()))
    for parameter in document["data"]["parameters"][:2]:
        parameter["type"] = "datetime"
    document["data"]["datasets"][0]["filter"]["items"] = document["data"]["datasets"][0]["filter"][
        "items"
    ][1:]
    definition = ReportDefinition.model_validate(document)
    values = resolve_parameters(definition, {}, today=date(2025, 6, 10)).values
    assert values["data_inicial"] == datetime(2025, 6, 1, 0, 0)
    assert values["data_final"] == datetime(2025, 6, 30, 23, 59, 59)


# --- Conferência do documento (regras novas da 2.1) --------------------------------------------


@pytest.fixture
async def token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def source_id(client: AsyncClient, token: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, token, hr_demo)
    await discover(client, token, source, ["hr"])
    return source


async def test_document_rules_for_options_and_relative_defaults(
    client: AsyncClient, token: str, source_id: str
) -> None:
    document = with_parameters(source_id)
    parameters = document["data"]["parameters"]
    parameters[2]["options"].append({"value": "ACTIVE", "label": "Ativo de novo"})
    parameters[2]["default"] = ["ACTIVE", "FERIAS"]
    parameters[3]["default"] = {"relative": "today"}
    parameters[0]["options"] = [{"value": "2025-01-01", "label": "Ano novo"}]
    response = await client.post(
        "/api/v1/reports/validate", json=document, headers=auth_header(token)
    )
    found = {issue["path"]: issue["message"] for issue in response.json()["errors"]}
    assert found == {
        "data.parameters[0].options": "Opções fixas valem para texto e número inteiro.",
        "data.parameters[2].options[3].value": "A opção “ACTIVE” aparece duas vezes.",
        "data.parameters[2].default": "O valor padrão “FERIAS” não está entre as opções.",
        "data.parameters[3].default": "Padrão relativo (como “início do mês”) só vale para datas.",
    }


# --- Rota e relatório rodando com as respostas ------------------------------------------------


async def test_parameters_route(client: AsyncClient, token: str, source_id: str) -> None:
    url = "/api/v1/reports/parameters"
    document = with_parameters(source_id)
    response = await client.post(url, json={"definition": document}, headers=auth_header(token))
    assert response.status_code == 200, response.text
    body = response.json()
    today = local_today()
    first = body["parameters"][0]
    assert body["valid"] is True
    assert (first["key"], first["default"], first["value"]) == (
        "data_inicial",
        today.replace(day=1).isoformat(),
        today.replace(day=1).isoformat(),
    )
    assert body["parameters"][2]["options"][1] == {"value": "ON_LEAVE", "label": "Afastado"}

    answered = await client.post(
        url,
        json={"definition": document, "values": {"salario_minimo": "abc", "matricula": 7}},
        headers=auth_header(token),
    )
    body = answered.json()
    assert body["valid"] is False
    assert [issue["path"] for issue in body["errors"]] == ["values.salario_minimo"]
    assert body["parameters"][4]["value"] == 7

    assert (await client.post(url, json=document, headers=auth_header(token))).json()["error"][
        "code"
    ] == "invalid_request"
    broken = with_parameters(source_id)
    broken["data"]["datasets"][0]["fields"][0]["ref"]["column"] = "apelido"
    response = await client.post(url, json={"definition": broken}, headers=auth_header(token))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_definition"


async def test_report_runs_with_the_resolved_answers(
    session: AsyncSession, settings: Settings, make_user: UserFactory, source_id: str
) -> None:
    user: User = await make_user(role="admin")
    service = QueryService(session, settings, user, ClientInfo())
    document = with_parameters(source_id)
    [plan] = await service.plans(document)
    definition = ReportDefinition.model_validate(document)

    answers = {"data_inicial": "2000-01-01", "data_final": "2030-12-31", "situacoes": ["ON_LEAVE"]}
    resolved = resolve_parameters(definition, answers)
    assert resolved.errors == []
    _, result = await service.run(plan, resolved.values)
    assert len(result.rows) == 27  # afastados, sem filtro de salário nem matrícula
    assert result.report_totals == (27, Decimal("137514.74"))

    answers["salario_minimo"] = "100000"
    _, result = await service.run(plan, resolve_parameters(definition, answers).values)
    assert result.rows == [] and result.report_totals == (0, None)
