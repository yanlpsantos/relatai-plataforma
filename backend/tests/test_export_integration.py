"""Integração da exportação: banco fictício de RH → PDF e Excel, conferidos contra uma
consulta feita direto no banco (fora do RelatAI), registro a registro e total a total."""

import io
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg
from httpx import AsyncClient
from openpyxl import load_workbook

from app.reports.formatting import format_value
from tests.conftest import DemoEngine, auth_header
from tests.test_catalog import create_source, discover
from tests.test_report_definition import example
from tests.test_report_export import pages_text
from tests.test_saved_reports import URL, admin, create, source_id  # noqa: F401

SINCE = "2020-01-01"
# O mesmo que o relatório de exemplo pede: ativos admitidos a partir de SINCE.
DIRECT = """
select d.name, e.registration_number, e.full_name, p.title, m.full_name,
       e.admission_date, e.salary
from hr.employees e
left join hr.departments d on d.id = e.department_id
left join hr.positions p on p.id = e.position_id
left join hr.employees m on m.id = e.manager_id
where e.status = 'ACTIVE' and e.admission_date >= %s
"""


def direct(connection: dict[str, Any]) -> list[tuple[Any, ...]]:
    with psycopg.connect(
        host=connection["host"],
        port=connection["port"],
        dbname=connection["database"],
        user=connection["username"],
        password=connection["password"],
    ) as conn:
        return conn.execute(DIRECT, (date.fromisoformat(SINCE),)).fetchall()


def normalized(row: tuple[Any, ...]) -> tuple[Any, ...]:
    """Mesma forma para o banco e para a planilha: texto, data e centavos."""
    department, registration, name, title, manager, admission, salary = row
    if isinstance(admission, datetime):
        admission = admission.date()
    cents = None if salary is None else Decimal(str(salary)).quantize(Decimal("0.01"))
    return (department, str(registration), name, title, manager, admission, cents)


def sheet_rows(content: bytes) -> tuple[list[Any], list[tuple[Any, ...]]]:
    book = load_workbook(io.BytesIO(content))
    assert len(book.sheetnames) == 1
    assert book.active is not None
    rows = [list(row) for row in book.active.iter_rows(values_only=True)]
    # Colunas: Departamento (agrupamento), Matrícula, Nome, Cargo, Gestor, Admissão, Anos, Salário.
    # Os registros (sem as linhas de subtotal e de total geral, que são fórmulas).
    records = [row for row in rows[1:] if not str(row[1] or "").startswith("=")]
    body = [normalized((*row[:6], row[7])) for row in records]
    return rows[0], body


def with_schema(document: dict[str, Any], schema: str) -> dict[str, Any]:
    dataset = document["data"]["datasets"][0]
    dataset["root"]["schema"] = schema
    for join in dataset["joins"]:
        join["table"]["schema"] = schema
    return document


async def export(client: AsyncClient, token: str, report_id: str, kind: str) -> bytes:
    response = await client.post(
        f"{URL}/{report_id}/export/{kind}",
        json={"values": {"admitidos_desde": SINCE}},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    assert "x-export-truncated" not in response.headers
    return response.content


async def test_files_match_the_database(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
    hr_demo: dict[str, Any],
) -> None:
    expected = sorted((normalized(row) for row in direct(hr_demo)), key=repr)
    assert expected, "o banco fictício deveria ter colaboradores ativos"
    report = (await create(client, admin, example(source_id), name="Integração")).json()

    # Excel: exatamente os mesmos registros e valores do banco.
    header, rows = sheet_rows(await export(client, admin, report["id"], "excel"))
    assert header[0] == "Nome do departamento"
    assert sorted(rows, key=repr) == expected
    # Na ordem do relatório: por departamento e, dentro dele, por nome.
    assert [row[0] for row in rows] == sorted(row[0] for row in rows)

    # PDF: quantidade, soma da folha e o subtotal de cada departamento.
    text = "\n".join(pages_text(await export(client, admin, report["id"], "pdf")))
    total = sum((row[6] or Decimal(0) for row in expected), Decimal(0))
    assert f"Total: {format_value(len(expected), 'integer')}" in text
    assert format_value(total, "currency_brl") in text
    departments: dict[str, Decimal] = {}
    for row in expected:
        departments[row[0]] = departments.get(row[0], Decimal(0)) + (row[6] or Decimal(0))
    for department, subtotal in departments.items():
        assert f"Subtotal de {department}" in text
        assert format_value(subtotal, "currency_brl") in text, department


async def test_same_excel_in_every_database(
    client: AsyncClient,
    admin: str,  # noqa: F811
    source_id: str,  # noqa: F811
    demo_engine: DemoEngine,
) -> None:
    base = (await create(client, admin, example(source_id), name="Base")).json()
    expected = sheet_rows(await export(client, admin, base["id"], "excel"))

    other = await create_source(client, admin, demo_engine.connection())
    schemas = await client.get(f"/api/v1/datasources/{other}/schemas", headers=auth_header(admin))
    [schema] = [s["name"] for s in schemas.json() if s["tables"] == 4]
    await discover(client, admin, other, [schema])
    document = with_schema(example(other), schema)
    report = (await create(client, admin, document, name=f"Em {demo_engine.kind}")).json()
    header, rows = sheet_rows(await export(client, admin, report["id"], "excel"))
    assert header == expected[0], demo_engine.kind
    assert sorted(rows, key=repr) == sorted(expected[1], key=repr), demo_engine.kind
