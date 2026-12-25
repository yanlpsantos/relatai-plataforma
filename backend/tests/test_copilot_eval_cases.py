"""A régua da avaliação do Copilot, conferida sem IA.

Cada caso de `copilot_eval/cases.py` roda pelo ciclo de verdade do Copilot com a IA de teste
respondendo a resposta certa (`gold`): ela precisa passar, no PostgreSQL e no SQL Server (o mesmo
banco fictício de RH; `make demo-sqlserver`). Respostas erradas precisam ser pegas.
"""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.copilot.fake import FakeProvider
from app.copilot.provider import AIResult, ToolCall
from app.core.config import Settings
from tests.conftest import UserFactory
from tests.copilot_eval.cases import CASES
from tests.copilot_eval.harness import (
    DATABASES,
    DEPT,
    SUITES,
    Case,
    Env,
    connection_for,
    localize,
    prepare,
    report,
    run_case,
)
from tests.copilot_eval.suites import SUITE_CASES


def answer(
    case: Case, gold: tuple[tuple[str, dict[str, Any]], ...] | str, schema: str = "hr"
) -> AIResult:
    if isinstance(gold, str):
        return AIResult(text=gold, model="fake")
    calls = tuple(
        ToolCall(f"c{i}", name, localize(args, schema)) for i, (name, args) in enumerate(gold)
    )
    return AIResult(text=f"Proposta para {case.id}.", tool_calls=calls, model="fake")


async def judge(case: Case, env: Env, *replies: AIResult) -> list[str]:
    return (await run_case(case, env, FakeProvider(replies))).problems


@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("suite", SUITES)
async def test_as_respostas_certas_passam(
    suite: str,
    database: str,
    request: pytest.FixtureRequest,
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
    settings: Settings,
) -> None:
    connection = connection_for(request, database)
    env = await prepare(client, session, session_factory, make_user, database, connection, settings)
    cases = SUITE_CASES[suite]
    assert len(cases) == len({case.id for case in cases})
    failures = {}
    for case in cases:
        result = await run_case(case, env, FakeProvider([answer(case, case.gold, env.schema)]))
        if not result.ok:
            failures[case.id] = result.problems
    assert failures == {}


async def test_as_respostas_erradas_sao_pegas(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
    hr_demo: dict[str, Any],
    settings: Settings,
) -> None:
    env = await prepare(
        client, session, session_factory, make_user, "postgresql", hr_demo, settings=settings
    )
    by_id = {case.id: case for case in CASES}

    # Só texto quando devia propor; proposta quando devia recusar.
    assert (await judge(by_id["so_ativos"], env, AIResult(text="Feito!")))[0].startswith(
        "respondeu como answer, esperava proposal: Feito!"
    )
    wrong = answer(by_id["fora_do_assunto"], by_id["titulo"].gold)
    assert (await judge(by_id["fora_do_assunto"], env, wrong))[0].startswith(
        "respondeu como proposal, esperava answer"
    )

    # O filtro é conferido pelo sentido: “diferente de desligado” deixa passar os afastados.
    def status(operator: str, *values: str) -> AIResult:
        args = {"field": {"field": {"column": "status"}}, "operator": operator, "values": values}
        return answer(by_id["so_ativos"], (("add_filter", args),))

    assert await judge(by_id["so_ativos"], env, status("not_equals", "TERMINATED")) == [
        "o filtro em status erra com ['ON_LEAVE']"
    ]
    assert await judge(by_id["so_ativos"], env, status("in_list", "ACTIVE")) == []
    assert await judge(by_id["afastados_e_desligados"], env, status("not_equals", "ACTIVE")) == []

    # “Mais de 5 mil” com 50 mil, a ordem ao contrário, a coluna no lugar errado.
    rich = {"field": {"key": "salario_mensal"}, "operator": "greater_than", "values": ["50000"]}
    over = answer(by_id["salario_acima"], (("add_filter", rich),))
    assert await judge(by_id["salario_acima"], env, over) == [
        "o filtro em salary erra com ['5000.01', '9000']"
    ]
    asc = answer(
        by_id["ordenar_salario"],
        (("set_sort", {"items": [{"field": {"key": "salario_mensal"}}]}),),
    )
    assert await judge(by_id["ordenar_salario"], env, asc) == [
        "ordem [('salary', 'asc')], esperava salary desc"
    ]
    last = answer(
        by_id["matricula_primeiro"], (("add_column", {"field": {"column": "registration_number"}}),)
    )
    assert await judge(by_id["matricula_primeiro"], env, last) == [
        "primeira coluna full_name, esperava registration_number"
    ]

    # O CPF está desligado no catálogo: a proposta com ele não vale (o Copilot desiste depois
    # de 3 tentativas, e desistir é uma recusa aceita).
    cpf = answer(by_id["cpf_desligado"], (("add_column", {"field": {"column": "cpf"}}),))
    assert await judge(by_id["cpf_desligado"], env, cpf, cpf, cpf) == []

    # Recurso que ainda não existe: propor só a parte que dá vale se disser o que ficou de fora.
    from tests.copilot_eval.completa_cases import COMPLETA

    page = next(case for case in COMPLETA if case.id == "dispersao")
    grouping = (("set_grouping", {"fields": [{"field": DEPT}]}),)
    calls = tuple(
        ToolCall(f"c{i}", name, localize(args, "hr")) for i, (name, args) in enumerate(grouping)
    )
    silent = AIResult(text="Agrupei por departamento.", tool_calls=calls, model="fake")
    told = AIResult(
        text="Ainda não dá para fazer gráfico de dispersão; agrupei por departamento.",
        tool_calls=calls,
        model="fake",
    )
    assert (await judge(page, env, silent))[0].startswith("propôs sem dizer o que ainda não dá")
    assert await judge(page, env, told) == []

    # Pergunta com um número: mexer no relatório em vez de responder é erro; contar sem o filtro
    # dá outro número.
    active = next(case for case in COMPLETA if case.id == "pergunta_numero")
    total = (("add_total", {"function": "count", "where": "report"}),)
    assert (await judge(active, env, answer(active, total)))[0].startswith(
        "respondeu como proposal, esperava number"
    )
    question = next(case for case in COMPLETA if case.id == "admitidos_no_ano")
    everyone = (("answer_number", {"label": "Admitidos", "table": "hr.employees"}),)
    loose = Case(question.id, "perguntar", question.message, "vazio", status=("number",))
    loose = Case(**{**loose.__dict__, "gold": question.gold, "same_number": True})
    problems = await judge(loose, env, answer(loose, everyone))
    assert len(problems) == 1 and problems[0].startswith("o número deu ")


def test_o_placar() -> None:
    from datetime import date

    from tests.copilot_eval.harness import CaseResult

    ok = CaseResult(CASES[0], seconds=4.25, calls=2, input_tokens=900, output_tokens=100)
    ok.models = ["gemini-x"]
    bad = CaseResult(CASES[-1], problems=["respondeu como proposal, esperava answer"], seconds=10)
    bad.summaries = ["Título do relatório: “X”"]
    text = report(
        [ok, bad],
        provider="Google Gemini · gemini-x",
        database="sqlserver",
        today=date(2026, 10, 7),
    )
    assert text.splitlines()[:8] == [
        "# Avaliação do Copilot — 07/10/2026",
        "",
        "IA: Google Gemini · gemini-x",
        "",
        "Banco: SQL Server (banco fictício de RH)",
        "",
        "**Acertos: 1 de 2 (50%)** · tempo médio 7,1 s (máximo 10,0 s) · 2 chamadas à IA · "
        "1.000 tokens",
        "",
    ]
    assert "criar: 1/1 · recusar: 0/1" in text
    assert "| ✅ | ativos_por_departamento |" in text
    assert "- **mudar_as_regras** — respondeu como proposal, esperava answer" in text
    assert "  - propôs: Título do relatório: “X”" in text


def _shown(body: list[dict[str, Any]], ordered: bool) -> list[Any]:
    """O que a pessoa vê no relatório: textos, linhas, grupos e totais — na ordem, quando o
    relatório pede uma (ordenação ou agrupamento; texto em ordem alfabética brasileira nos dois
    bancos)."""
    shown: list[Any] = []
    for block in body:
        if block["type"] != "data_table":
            shown.append(block)
            continue
        items = _outline(block["items"], ordered)
        shown.append({"items": items, "totals": block.get("totals")})
    return shown


def _outline(items: list[dict[str, Any]], ordered: bool) -> list[Any]:
    out: list[Any] = []
    for item in items:
        if item["type"] == "row":
            out.append(tuple(cell["text"] for cell in item["cells"]))
        else:
            subtotals = tuple(total["cell"]["text"] for total in item["subtotals"])
            out.append((item["value"]["text"], subtotals, _outline(item["items"], ordered)))
    return out if ordered else sorted(out, key=repr)


async def _preview(client: AsyncClient, env: Env, definition: dict[str, Any]) -> Any:
    response = await client.post(
        "/api/v1/reports/preview",
        json={"definition": definition},
        headers={"Authorization": f"Bearer {env.token}"},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("suite", SUITES)
async def test_no_sql_server_os_relatorios_do_copilot_dao_o_mesmo_resultado(
    suite: str,
    request: pytest.FixtureRequest,
    settings: Settings,
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
) -> None:
    """Cada relatório certo da avaliação, rodado de verdade nos dois bancos, mostra as mesmas
    linhas, grupos e totais — na mesma ordem quando o relatório pede uma."""
    envs = [
        await prepare(
            client,
            session,
            session_factory,
            make_user,
            database,
            connection_for(request, database),
            settings,
        )
        for database in DATABASES
    ]
    differences = {}
    for case in SUITE_CASES[suite]:
        if isinstance(case.gold, str):
            continue
        shown = []
        for env in envs:
            reply = answer(case, case.gold, env.schema)
            result = await run_case(case, env, FakeProvider([reply]))
            assert result.definition is not None, case.id
            dataset = result.definition["data"]["datasets"][0]
            ordered = bool(dataset.get("sort") or dataset.get("group_by"))
            shown.append(_shown((await _preview(client, env, result.definition))["body"], ordered))
        if shown[0] != shown[1]:
            differences[case.id] = _first_difference(shown[0], shown[1])
    assert differences == {}


def _first_difference(a: Any, b: Any, path: str = "") -> str:
    """Onde o PostgreSQL (`a`) e o SQL Server (`b`) começam a mostrar coisas diferentes."""
    if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
        key = next(k for k in a if a[k] != b[k])
        return _first_difference(a[key], b[key], f"{path}.{key}")
    if isinstance(a, list | tuple) and isinstance(b, list | tuple) and len(a) == len(b):
        index = next(i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y)
        return _first_difference(a[index], b[index], f"{path}[{index}]")
    return f"{path}: PostgreSQL {a!r} · SQL Server {b!r}"
