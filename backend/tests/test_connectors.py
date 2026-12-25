"""Conectores de MySQL, MariaDB, SQL Server e Oracle.

Os testes unitários rodam sempre. Os de integração usam o mesmo banco fictício de RH em cada
banco (make demo-mysql, demo-mariadb, demo-sqlserver, demo-oracle) e são pulados quando o
servidor correspondente não está ligado.
"""

import socket
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.connectors.base import (
    ConnectionParams,
    ConnectionTestResult,
    ConnectorKind,
    FailureCategory,
    ProbeFailure,
    ensure_reachable,
)
from app.connectors.mysql import MySQLConnector, grants_allow_writes, server_version
from app.connectors.network import NetworkPolicy
from app.connectors.oracle import OracleConnector, error_codes
from app.connectors.registry import connector_class
from app.connectors.sqlserver import (
    SqlServerConnector,
    connection_string,
    odbc_value,
)
from app.connectors.sqlserver import server_version as sqlserver_version
from app.datasources.schemas import ConnectionTestRequest
from tests.conftest import DemoEngine, UserFactory, auth_header, login

F = FailureCategory

# --- MySQL / MariaDB ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("8.4.3", "MySQL 8.4.3"),
        ("11.4.4-MariaDB-ubu2404", "MariaDB 11.4.4"),
        ("5.5.5-10.11.6-MariaDB-1:10.11.6+maria~ubu2204", "MariaDB 10.11.6"),
    ],
)
def test_mysql_server_version(raw: str, expected: str) -> None:
    assert server_version(raw) == expected


@pytest.mark.parametrize(
    ("grants", "can_write"),
    [
        (["GRANT USAGE ON *.* TO `leitor`@`%`"], False),
        (["GRANT USAGE ON *.* TO `leitor`@`%`", "GRANT SELECT ON `hr`.* TO `leitor`@`%`"], False),
        (["GRANT SELECT (`id`, `nome`) ON `hr`.`t` TO `leitor`@`%`"], False),
        (["GRANT `papel`@`%` TO `leitor`@`%`"], False),  # concessão de papel, sem privilégio
        (["GRANT PROXY ON ''@'' TO 'root'@'%' WITH GRANT OPTION"], False),
        (["GRANT ALL PRIVILEGES ON `hr`.* TO `dono`@`%`"], True),
        (["GRANT SELECT, INSERT ON `hr`.* TO `papel`"], True),  # MariaDB lista o papel ativo
        (["GRANT SELECT, UPDATE (`salario`) ON `hr`.`t` TO `x`@`%`"], True),
        (["grant delete on *.* to `x`@`%`"], True),
    ],
)
def test_mysql_write_privileges(grants: list[str], can_write: bool) -> None:
    assert grants_allow_writes(grants) is can_write


@pytest.mark.parametrize(
    ("args", "category"),
    [
        ((1045, "Access denied for user 'x'@'10.0.0.1'"), F.AUTH_FAILED),
        ((1049, "Unknown database 'folha'"), F.DATABASE_NOT_FOUND),
        ((1044, "Access denied for user 'x'@'%' to database 'y'"), F.DATABASE_ACCESS_DENIED),
        ((1130, "Host '10.0.0.9' is not allowed to connect"), F.NOT_ALLOWED),
        ((2003, "Can't connect ([Errno 111] Connection refused)"), F.CONNECTION_REFUSED),
        ((2003, "Can't connect to MySQL server on '10.0.0.1' (timed out)"), F.TIMEOUT),
        ((2003, "Can't connect ([SSL: WRONG_VERSION_NUMBER] wrong version)"), F.SSL_ERROR),
        ((2059, "Authentication plugin 'auth_gssapi_client' not configured"), F.UNSUPPORTED),
        ((9999, "outra coisa"), F.UNKNOWN),
    ],
)  # fmt: skip
def test_mysql_errors_are_classified(args: tuple[int, str], category: FailureCategory) -> None:
    assert MySQLConnector.classify(Exception(*args)) == category


# --- SQL Server ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("version", "edition", "expected"),
    [
        ("16.0.4295.3", 3, "SQL Server 2022 (16.0.4295.3)"),
        ("13.0.6300.2", 2, "SQL Server 2016 (13.0.6300.2)"),
        ("12.0.2000.8", 5, "Azure SQL Database (12.0.2000.8)"),
        ("99.0.1", 3, "SQL Server (99.0.1)"),
        (None, None, "SQL Server"),
    ],
)
def test_sqlserver_version(version: str | None, edition: int | None, expected: str) -> None:
    assert sqlserver_version(version, edition) == expected


def test_sqlserver_connection_string_escapes_user_values() -> None:
    assert odbc_value("a;b}c=d") == "{a;b}}c=d}"
    built = connection_string(
        "10.0.0.5", 1433, "RH;Encrypt=no", "ana", "x}y;z", encrypt="Mandatory"
    )
    assert "Server=tcp:10.0.0.5,1433;" in built
    assert "Database={RH;Encrypt=no};" in built  # não vira uma opção a mais
    assert "PWD={x}}y;z};" in built
    assert "Encrypt=Mandatory;" in built
    assert connection_string("fd00::5", 1433, "d", "u", "p", encrypt="Optional").startswith(
        "Server=tcp:[fd00::5],1433;"
    )


class _DriverError(Exception):
    def __init__(self, ddbc_error: str) -> None:
        super().__init__(f"Driver Error: x; DDBC Error: {ddbc_error}")
        self.ddbc_error = ddbc_error


@pytest.mark.parametrize(
    ("message", "category"),
    [
        ("[Microsoft][SQL Server]Login failed for user 'x'.", F.AUTH_FAILED),
        ("[Microsoft][SQL Server]Login failed for user 'x'. Reason: The account is disabled.",
         F.NOT_ALLOWED),
        ('[Microsoft][SQL Server]Cannot open database "RH" requested by the login.',
         F.DATABASE_ACCESS_DENIED),
        ("[Microsoft]SSL Provider: [SSL routines::unsupported protocol]", F.SSL_ERROR),
        ("[Microsoft]TCP Provider: Error code 0x102", F.TIMEOUT),
    ],
)  # fmt: skip
def test_sqlserver_errors_are_classified(message: str, category: FailureCategory) -> None:
    error = _DriverError(message)
    assert SqlServerConnector.classify(error) == category
    assert SqlServerConnector.describe(error) == message  # só a parte útil para o TI


def test_sqlserver_login_failure_explains_the_ambiguity() -> None:
    # O SQL Server não diz se foi a senha ou o banco: a mensagem pede para conferir os dois.
    assert "nome do banco" in SqlServerConnector.failure_messages[FailureCategory.AUTH_FAILED]


# --- Oracle -------------------------------------------------------------------------------------


class _OracleError(Exception):
    def __init__(self, full_code: str, message: str) -> None:
        inner = type("Inner", (), {"full_code": full_code, "message": message})()
        super().__init__(inner)
        self._message = message

    def __str__(self) -> str:
        return self._message


@pytest.mark.parametrize(
    ("code", "message", "category"),
    [
        ("ORA-01017", "ORA-01017: invalid credential or not authorized", F.AUTH_FAILED),
        ("ORA-28000", "ORA-28000: The account is locked.", F.NOT_ALLOWED),
        ("DPY-6005", 'DPY-6005: cannot connect. DPY-6001: Service "RH" is not registered',
         F.DATABASE_NOT_FOUND),
        ("DPY-6005", "DPY-6005: cannot connect. [Errno 111] Connection refused",
         F.CONNECTION_REFUSED),
        ("DPY-6005", "DPY-6005: cannot connect to database. timed out", F.TIMEOUT),
        ("DPY-3001", "DPY-3001: Native Network Encryption … only in thick mode", F.UNSUPPORTED),
    ],
)  # fmt: skip
def test_oracle_errors_are_classified(code: str, message: str, category: FailureCategory) -> None:
    assert OracleConnector.classify(_OracleError(code, message)) == category


def test_oracle_error_codes_include_the_wrapped_cause() -> None:
    error = _OracleError("DPY-6005", 'DPY-6005: cannot connect. DPY-6001: Service "X" not found')
    assert error_codes(error) == ["DPY-6005", "DPY-6001"]


def test_oracle_service_message_mentions_service_name() -> None:
    result = OracleConnector(
        ConnectionParams(host="h", port=1521, database="d", username="u", password="p"),
        network=NetworkPolicy(),
        connect_timeout=1,
    ).failure(FailureCategory.DATABASE_NOT_FOUND)
    assert "nome de serviço" in result.message


# --- Regras comuns --------------------------------------------------------------------------------


def test_unreachable_port_is_reported_as_refused() -> None:
    with socket.socket() as sock:  # porta livre, sem ninguém ouvindo
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with pytest.raises(ProbeFailure) as caught:
        ensure_reachable("127.0.0.1", port, timeout=2)
    assert caught.value.category is FailureCategory.CONNECTION_REFUSED


def _request(**fields: Any) -> ConnectionTestRequest:
    base = {"host": "10.0.0.5", "port": 1, "database": "d", "username": "u", "password": "p"}
    return ConnectionTestRequest.model_validate({**base, **fields})


def test_options_get_the_defaults_of_each_database() -> None:
    oracle = _request(kind="oracle")
    assert oracle.options.ssl_mode == "disable"  # TCP; TCPS só se pedido
    assert oracle.options.oracle_identifier == "service_name"
    postgres = _request(kind="postgresql", options={"oracle_identifier": "sid"})
    assert postgres.options.ssl_mode == "prefer"
    assert postgres.options.oracle_identifier is None  # não se aplica: descartado
    sid = _request(kind="oracle", options={"oracle_identifier": "sid", "ssl_mode": "require"})
    assert (sid.options.ssl_mode, sid.options.oracle_identifier) == ("require", "sid")


def test_ssl_options_are_checked_per_database() -> None:
    with pytest.raises(ValidationError, match="indisponível para Oracle"):
        _request(kind="oracle", options={"ssl_mode": "prefer"})


def test_named_instance_in_host_gets_a_helpful_error() -> None:
    with pytest.raises(ValidationError, match="instância nomeada"):
        _request(kind="sqlserver", host="SRV01\\RH")


# --- Integração com os bancos fictícios ----------------------------------------------------------

EXPECTED_VERSION = {
    "mysql": "MySQL 8.",
    "mariadb": "MariaDB 11.",
    "sqlserver": "SQL Server 2022",
    "oracle": "Oracle 23.",
}
# Banco inexistente: MySQL/MariaDB não revelam se existe; o SQL Server responde "login failed".
MISSING_DATABASE = {
    "mysql": FailureCategory.DATABASE_ACCESS_DENIED,
    "mariadb": FailureCategory.DATABASE_ACCESS_DENIED,
    "sqlserver": FailureCategory.AUTH_FAILED,
    "oracle": FailureCategory.DATABASE_NOT_FOUND,
}


def connect(engine: DemoEngine, **overrides: Any) -> ConnectionTestResult:
    data = engine.connection(**overrides)
    params = ConnectionParams(
        host=data["host"],
        port=data["port"],
        database=data["database"],
        username=data["username"],
        password=data["password"],
        options=data.get("options", {}),
    )
    cls = connector_class(ConnectorKind(engine.kind))
    return cls(params, network=NetworkPolicy(), connect_timeout=5).test_connection()


def test_reader_connects_and_is_read_only(demo_engine: DemoEngine) -> None:
    result = connect(demo_engine)
    assert result.ok, result.detail
    assert result.server_version is not None
    assert result.server_version.startswith(EXPECTED_VERSION[demo_engine.kind])
    assert result.read_only is True
    assert result.latency_ms is not None


def test_every_ssl_option_works(demo_engine: DemoEngine) -> None:
    if demo_engine.kind == "oracle":
        pytest.skip("Oracle: TCPS usa outra porta do listener, que o banco fictício não abre")
    for mode in connector_class(ConnectorKind(demo_engine.kind)).ssl_modes:
        result = connect(demo_engine, options={"ssl_mode": mode})
        assert result.ok, f"{mode}: {result.detail}"


def test_owner_is_flagged_as_able_to_write(demo_engine: DemoEngine) -> None:
    result = connect(demo_engine, username=demo_engine.owner, password=demo_engine.owner_password)
    assert result.ok, result.detail
    assert result.read_only is False


def test_wrong_password(demo_engine: DemoEngine) -> None:
    result = connect(demo_engine, password="senha-errada")
    assert result.category is FailureCategory.AUTH_FAILED
    assert result.detail  # texto técnico para o TI


def test_missing_database(demo_engine: DemoEngine) -> None:
    result = connect(demo_engine, database="nao_existe")
    assert result.category is MISSING_DATABASE[demo_engine.kind]


def test_closed_port(demo_engine: DemoEngine) -> None:
    result = connect(demo_engine, port=demo_engine.port + 1)
    assert result.category is FailureCategory.CONNECTION_REFUSED


async def test_create_through_the_api(
    client: AsyncClient, make_user: UserFactory, demo_engine: DemoEngine
) -> None:
    token = await login(client, (await make_user(role="admin")).email)
    body = {"name": f"RH ({demo_engine.kind})", **demo_engine.connection()}
    response = await client.post("/api/v1/datasources", json=body, headers=auth_header(token))
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["status"] == "ok", created["test"]
    assert created["read_only"] is True
    assert created["kind_label"] == connector_class(ConnectorKind(demo_engine.kind)).label
    assert (
        created["options"]["ssl_mode"]
        == connector_class(ConnectorKind(demo_engine.kind)).ssl_modes[0]
    )
