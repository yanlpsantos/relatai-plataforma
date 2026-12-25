"""Filtros com vários valores (texto com vírgulas) e a lupa: pesquisa de registros no banco."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.catalog.values import lookup_query
from app.reports.definition import ReportDefinition
from app.reports.lookup import lookup_field
from app.reports.parameters import resolve_parameters, split_list
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover
from tests.test_saved_reports import create

URL = "/api/v1/reports"


def root(column: str) -> dict[str, str]:
    return {"table": "root", "column": column}


def employees(source_id: str, schema: str = "hr") -> dict[str, Any]:
    """Colaboradores com quatro perguntas: matrículas (várias), departamento (código de uma
    ligação), situação (texto) e admitidos desde (data — sem lupa)."""

    def condition(column: str, operator: str, param: str) -> dict[str, Any]:
        field = {"table": "root", "column": column}
        return {"type": "condition", "field": field, "operator": operator, "param": param}

    return {
        "schema_version": 1,
        "data": {
            "parameters": [
                {
                    "key": "matriculas",
                    "label": "Matrículas",
                    "type": "integer",
                    "multiple": True,
                    "required": False,
                },
                {"key": "depto", "label": "Departamento", "type": "integer", "required": False},
                {"key": "situacao", "label": "Situação", "type": "text", "required": False},
                {"key": "desde", "label": "Admitidos desde", "type": "date", "required": False},
            ],
            "datasets": [
                {
                    "key": "dados",
                    "source_id": source_id,
                    "root": {"schema": schema, "table": "employees"},
                    "fields": [
                        {"key": "matricula", "ref": root("registration_number")},
                        {"key": "nome", "ref": root("full_name")},
                    ],
                    "filter": {
                        "type": "group",
                        "op": "and",
                        "items": [
                            condition("registration_number", "in_list", "matriculas"),
                            condition("department_id", "equals", "depto"),
                            condition("status", "equals", "situacao"),
                            condition("admission_date", "greater_or_equal", "desde"),
                        ],
                    },
                    "sort": [{"key": "matricula"}],
                }
            ],
        },
        "layout": {
            "body": [
                {
                    "type": "data_table",
                    "dataset": "dados",
                    "columns": [{"key": "matricula"}, {"key": "nome"}],
                },
            ]
        },
    }


@pytest.fixture
async def token(client: AsyncClient, make_user: UserFactory) -> str:
    return await login(client, (await make_user(role="admin")).email)


@pytest.fixture
async def source_id(client: AsyncClient, token: str, hr_demo: dict[str, Any]) -> str:
    source = await create_source(client, token, hr_demo)
    await discover(client, token, source, ["hr"])
    return source


async def lookup(
    client: AsyncClient, token: str, document: dict[str, Any], key: str, **extra: Any
) -> Any:
    return await client.post(
        f"{URL}/parameters/lookup",
        json={"definition": document, "key": key, **extra},
        headers=auth_header(token),
    )


def plain(text: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def rows(report: dict[str, Any]) -> list[tuple[str, ...]]:
    table = report["body"][0]
    return [tuple(cell["text"] for cell in item["cells"]) for item in table["items"]]


# --- Sem banco -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1016,1017,2025,3040,4050", ["1016", "1017", "2025", "3040", "4050"]),
        (" 1016 , 1017;2025\n3040 ", ["1016", "1017", "2025", "3040"]),
        ("1016,,1017, ,", ["1016", "1017"]),
        ('"Silva, João", Souza', ["Silva, João", "Souza"]),
    ],
)
def test_lista_digitada(text: str, expected: list[str]) -> None:
    assert split_list(text) == expected


def test_respostas_em_lista() -> None:
    definition = ReportDefinition.model_validate(employees("00000000-0000-0000-0000-000000000001"))
    resolved = resolve_parameters(definition, {"matriculas": "1016, 1017,1016,,2025"})
    assert resolved.errors == []
    assert resolved.values["matriculas"] == [1016, 1017, 2025]  # repetidos e vazios saem
    resolved = resolve_parameters(definition, {"matriculas": [1016, "x"]})
    assert resolved.errors[0].message == "Matrículas: o valor “x” precisa ser um número inteiro."
    # Valor único continua como antes: lista não vale.
    resolved = resolve_parameters(definition, {"depto": [1, 2]})
    assert resolved.errors[0].message == "Departamento: informe um valor só."


def test_qual_pergunta_tem_lupa() -> None:
    definition = ReportDefinition.model_validate(employees("00000000-0000-0000-0000-000000000001"))
    assert [
        key for key in ("matriculas", "depto", "situacao", "desde") if lookup_field(definition, key)
    ] == ["matriculas", "depto", "situacao"]


@pytest.mark.parametrize("dialect", ["postgresql", "mssql", "oracle", "mysql"])
def test_pesquisa_vai_como_parametro(dialect: str) -> None:
    from sqlalchemy.dialects import mssql, mysql, oracle, postgresql

    query = lookup_query(
        dialect,
        "hr",
        "employees",
        "registration_number",
        "integer",
        label="full_name",
        search="Ana'; DROP TABLE x;--",
        offset=50,
        limit=50,
    )
    engines = {"postgresql": postgresql, "mssql": mssql, "oracle": oracle, "mysql": mysql}
    compiled = query.compile(dialect=engines[dialect].dialect())
    assert "DROP TABLE" not in str(compiled)
    assert compiled.params["busca"] == "%ana'; drop table x;--%"


# --- Com o banco fictício de RH ------------------------------------------------------------------


async def test_varias_matriculas_e_a_lupa(
    client: AsyncClient, token: str, source_id: str, session: AsyncSession
) -> None:
    document = employees(source_id)
    questions = await client.post(
        f"{URL}/parameters", json={"definition": document}, headers=auth_header(token)
    )
    assert [(q["key"], q["multiple"], q["lookup"]) for q in questions.json()["parameters"]] == [
        ("matriculas", True, True),
        ("depto", False, True),
        ("situacao", False, True),
        ("desde", False, False),
    ]

    # A lupa da matrícula: matrícula e nome, em ordem, 50 por vez.
    first = (await lookup(client, token, document, "matriculas")).json()
    assert (first["value_title"], first["label_title"]) == ("Matrícula", "Nome completo")
    assert len(first["items"]) == 50 and first["has_more"] is True
    values = [item["value"] for item in first["items"]]
    assert values == sorted(values) and all(isinstance(v, int) for v in values)
    second = (await lookup(client, token, document, "matriculas", offset=50)).json()
    assert second["items"][0]["value"] > values[-1]

    # Busca pelo nome, sem diferença de maiúsculas e acentos, e pelo número.
    someone = first["items"][3]
    piece = someone["label"].split()[0][:4].upper()
    found = (await lookup(client, token, document, "matriculas", search=piece)).json()
    assert someone in found["items"]
    assert all(
        piece.lower() in plain(item["label"]).lower() or piece in str(item["value"])
        for item in found["items"]
    )
    by_number = (
        await lookup(client, token, document, "matriculas", search=str(someone["value"]))
    ).json()
    assert someone in by_number["items"]

    # Escolhidas na lupa, digitadas com vírgulas: só essas pessoas (no banco fictício, uma
    # matrícula pode se repetir em empresas diferentes — a lupa mostra cada pessoa).
    chosen = [item["value"] for item in first["items"][:3]]
    typed = f" {chosen[0]},{chosen[1]} ,, {chosen[2]},{chosen[0]}"
    report = await client.post(
        f"{URL}/preview",
        json={"definition": document, "values": {"matriculas": typed}},
        headers=auth_header(token),
    )
    assert report.status_code == 200, report.text
    expected = {
        (str(item["value"]), item["label"]) for item in first["items"] if item["value"] in chosen
    }
    assert set(rows(report.json())) == expected
    assert len(rows(report.json())) == len(expected)

    # Departamento é o código de uma ligação: a lista vem dos departamentos, com o nome.
    departments = (await lookup(client, token, document, "depto")).json()
    assert departments["label_title"] == "Nome do departamento"
    assert len(departments["items"]) == 16 and departments["has_more"] is False
    # Texto: os valores distintos, sem nome ao lado.
    status = (await lookup(client, token, document, "situacao")).json()
    assert status["label_title"] is None
    assert {item["value"] for item in status["items"]} == {"ACTIVE", "ON_LEAVE", "TERMINATED"}

    # Sem lupa: data; pergunta que não existe.
    assert (await lookup(client, token, document, "desde")).json()["error"]["code"] == (
        "lookup_not_available"
    )
    assert (await lookup(client, token, document, "nada")).status_code == 404

    # Auditoria: quem, qual campo e quantos — nunca o que foi pesquisado.
    logged = list(await session.scalars(select(AuditLog).where(AuditLog.action == "report.lookup")))
    assert logged and all(piece not in str(event.details) for event in logged)


async def test_lupa_do_relatorio_salvo_para_quem_roda(
    client: AsyncClient, token: str, source_id: str, make_user: UserFactory
) -> None:
    report = (await create(client, token, employees(source_id), name="Relação")).json()
    viewer = await login(client, (await make_user(role="viewer")).email)
    path = f"{URL}/{report['id']}/parameters/matriculas/lookup"
    response = await client.post(path, json={"search": ""}, headers=auth_header(viewer))
    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 50
    questions = await client.get(f"{URL}/{report['id']}/parameters", headers=auth_header(viewer))
    assert [q["lookup"] for q in questions.json()] == [True, True, True, False]
    response = await client.post(
        f"{URL}/{report['id']}/parameters/desde/lookup", json={}, headers=auth_header(viewer)
    )
    assert response.json()["error"]["code"] == "lookup_not_available"


async def test_lupa_nos_outros_bancos(
    client: AsyncClient, token: str, source_id: str, demo_engine: Any
) -> None:
    """A mesma pesquisa (página, busca e ordem) em cada banco suportado."""
    other = await create_source(client, token, demo_engine.connection())
    schemas = await client.get(f"/api/v1/datasources/{other}/schemas", headers=auth_header(token))
    [schema] = [s["name"] for s in schemas.json() if s["tables"] == 4]
    await discover(client, token, other, [schema])
    for search in ("", "an", "10"):
        expected = (
            await lookup(client, token, employees(source_id), "matriculas", search=search)
        ).json()
        got = (
            await lookup(client, token, employees(other, schema), "matriculas", search=search)
        ).json()
        assert got["items"] == expected["items"], search
    page = (await lookup(client, token, employees(other, schema), "matriculas", offset=50)).json()
    assert len(page["items"]) == 50
    chosen = [item["value"] for item in page["items"][:4]]
    report = await client.post(
        f"{URL}/preview",
        json={
            "definition": employees(other, schema),
            "values": {"matriculas": ",".join(map(str, chosen))},
        },
        headers=auth_header(token),
    )
    assert [int(row[0]) for row in rows(report.json())] == chosen


async def test_lupa_de_pergunta_com_lista_mostra_so_as_opcoes_com_o_nome(
    client: AsyncClient, token: str, source_id: str
) -> None:
    document = employees(source_id)
    every = (await lookup(client, token, document, "matriculas")).json()["items"]
    chosen = sorted({item["value"] for item in every[:6]})[:3]
    document["data"]["parameters"][0]["options"] = [
        {"value": value, "label": str(value)} for value in chosen
    ]
    page = (await lookup(client, token, document, "matriculas")).json()
    assert page["label_title"] == "Nome completo"
    assert {item["value"] for item in page["items"]} == set(chosen)
    assert all(item["label"] for item in page["items"])  # o nome do cadastro ao lado
