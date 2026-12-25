"""Ordem alfabética brasileira, igual em todos os bancos: nas tabelas e grupos dos relatórios e
nas listas de valores dos filtros. Sem ela, cada banco usa a própria regra — o PostgreSQL de
imagem Alpine, por exemplo, põe “Zélia” antes de “Álvaro” e as maiúsculas antes das minúsculas.

Os bancos extras rodam quando ligados (make demo-<banco>); os desligados são pulados.
"""

from typing import Any

from sqlalchemy import Select, String, literal, select, union_all
from sqlalchemy.dialects.mssql.base import MSDialect
from sqlalchemy.dialects.mysql.base import MySQLDialect
from sqlalchemy.dialects.oracle.base import OracleDialect
from sqlalchemy.dialects.postgresql.base import PGDialect
from sqlalchemy.engine import Dialect

from app.catalog.values import values_query
from app.connectors.base import ConnectionParams, ConnectorKind, DatabaseConnector
from app.connectors.network import NetworkPolicy
from app.connectors.registry import connector_class
from app.connectors.session import dialect_for, open_connection
from app.query_engine import dialects
from tests.conftest import DemoEngine

# Fora de ordem de propósito; o que se espera, sem diferenciar maiúsculas:
WORDS = [
    "Zélia", "Úrsula", "ANA", "Igor", "Analista Financeiro", "alvo", "Otávio", "Érica",
    "Ícaro", "Ana", "Eduardo", "Óscar", "Analista de Logística", "Álvaro", "Ulisses", "Alvo",
    "ana",
]  # fmt: skip
EXPECTED = [
    "álvaro", "alvo", "alvo", "ana", "ana", "ana", "analista de logística",
    "analista financeiro", "eduardo", "érica", "ícaro", "igor", "óscar", "otávio", "ulisses",
    "úrsula", "zélia",
]  # fmt: skip


def _connector(data: dict[str, Any]) -> DatabaseConnector:
    params = ConnectionParams(
        host=data["host"],
        port=data["port"],
        database=data["database"],
        username=data["username"],
        password=data["password"],
        options=data.get("options", {}),
    )
    cls = connector_class(ConnectorKind(data["kind"]))
    return cls(params, network=NetworkPolicy(), connect_timeout=5)


def _sorted(data: dict[str, Any], *, descending: bool = False) -> list[str]:
    connector = _connector(data)
    words = union_all(*(select(literal(w, String()).label("n")) for w in WORDS)).subquery()
    keys = dialects.alphabetical(dialect_for(connector).name, words.c.n)
    query = select(words.c.n).order_by(*(k.desc() if descending else k.asc() for k in keys))
    with open_connection(connector) as conn:
        return [row[0] for row in conn.execute(query)]


def _check(data: dict[str, Any]) -> None:
    found = _sorted(data)
    assert [word.casefold() for word in found] == EXPECTED
    # As grafias iguais ficam juntas, cada uma num bloco só (os grupos não se partem).
    assert found[3:6] in (["ANA", "Ana", "ana"], ["ana", "Ana", "ANA"])
    assert [word.casefold() for word in _sorted(data, descending=True)] == EXPECTED[::-1]


def test_postgresql(hr_demo: dict[str, Any]) -> None:
    _check(hr_demo)


def test_outros_bancos(demo_engine: DemoEngine) -> None:
    _check(demo_engine.connection())


def _sql(query: Select[Any], dialect: type[Dialect]) -> str:
    return str(query.compile(dialect=dialect())).replace("\n", " ")


def test_o_sql_de_cada_banco() -> None:
    expected = {
        "postgresql": (PGDialect, 'ORDER BY hr.employees.name COLLATE "und-x-icu"'),
        "mssql": (
            MSDialect,
            "ORDER BY hr.employees.name COLLATE Latin1_General_100_CI_AS, "
            "hr.employees.name COLLATE Latin1_General_100_BIN2",
        ),
        "oracle": (
            OracleDialect,
            "ORDER BY nlssort(hr.employees.name, 'NLS_SORT=GENERIC_M_CI'), hr.employees.name",
        ),
        "mysql": (
            MySQLDialect,
            "ORDER BY CONVERT(hr.employees.name USING utf8mb4) COLLATE utf8mb4_unicode_ci, "
            "CAST(hr.employees.name AS BINARY)",
        ),
    }
    for name, (dialect, order) in expected.items():
        sql = _sql(values_query(name, "hr", "employees", "name", "text", 10), dialect)
        assert "GROUP BY hr.employees.name " + order in sql, sql
    # Número: a ordem de sempre.
    sql = _sql(values_query("mssql", "hr", "employees", "id", "integer", 10), MSDialect)
    assert "ORDER BY hr.employees.id" in sql and "COLLATE" not in sql
