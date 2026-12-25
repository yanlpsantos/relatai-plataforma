"""Microsoft SQL Server (e Azure SQL) via mssql-python, o driver oficial da Microsoft.

O pacote já traz o driver ODBC 18; no sistema bastam libltdl7, libkrb5-3 e libgssapi-krb5-2
(instaladas no Dockerfile).
"""

from typing import ClassVar

import mssql_python

from app.connectors.base import (
    ConnectorKind,
    DatabaseConnector,
    FailureCategory,
    ServerProbe,
    SslMode,
    Stopwatch,
    classify_by_text,
    ensure_reachable,
)

# Pools de conexão ficam por conta do RelatAI (por fonte), nunca compartilhados pelo driver.
mssql_python.pooling(enabled=False)

_VERSION_SQL = """
SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128)),
       CAST(SERVERPROPERTY('EngineEdition') AS int)
"""

# Pode alterar dados? sysadmin; INSERT/UPDATE/DELETE/ALTER/CONTROL no banco (inclui db_owner e
# db_datawriter); ou permissão efetiva de escrita em alguma tabela (concedida no schema ou nela).
_CAN_WRITE_SQL = """
SELECT CASE WHEN
    IS_SRVROLEMEMBER('sysadmin') = 1
    OR EXISTS (
        SELECT 1 FROM fn_my_permissions(NULL, 'DATABASE')
        WHERE permission_name IN ('INSERT', 'UPDATE', 'DELETE', 'ALTER', 'CONTROL')
    )
    OR EXISTS (
        SELECT 1 FROM sys.tables t
        CROSS APPLY (SELECT QUOTENAME(SCHEMA_NAME(t.schema_id)) + '.' + QUOTENAME(t.name) AS name) o
        WHERE t.is_ms_shipped = 0
          AND (HAS_PERMS_BY_NAME(o.name, 'OBJECT', 'INSERT') = 1
               OR HAS_PERMS_BY_NAME(o.name, 'OBJECT', 'UPDATE') = 1
               OR HAS_PERMS_BY_NAME(o.name, 'OBJECT', 'DELETE') = 1)
    )
THEN 1 ELSE 0 END
"""

_RELEASES = {
    "11": "2012",
    "12": "2014",
    "13": "2016",
    "14": "2017",
    "15": "2019",
    "16": "2022",
    "17": "2025",
}

# O SQL Server responde "Login failed" tanto para senha errada quanto para banco inexistente ou
# sem acesso (por segurança, não diz qual): a mensagem para a pessoa avisa disso.
_PATTERNS: tuple[tuple[FailureCategory, tuple[str, ...]], ...] = (
    (FailureCategory.DATABASE_ACCESS_DENIED, ("cannot open database",)),
    (
        FailureCategory.NOT_ALLOWED,
        ("account is disabled", "currently locked", "has expired", "must be changed"),
    ),
    (FailureCategory.AUTH_FAILED, ("login failed",)),
    (FailureCategory.SSL_ERROR, ("ssl", "tls", "certificate", "encryption")),
    (FailureCategory.TIMEOUT, ("timeout", "timed out", "0x102")),
)


def server_version(product_version: str | None, engine_edition: int | None) -> str:
    version = product_version or ""
    if engine_edition == 5:
        name = "Azure SQL Database"
    elif engine_edition == 8:
        name = "Azure SQL Managed Instance"
    else:
        release = _RELEASES.get(version.split(".")[0])
        name = f"SQL Server {release}" if release else "SQL Server"
    return f"{name} ({version})" if version else name


def odbc_value(value: str) -> str:
    """Valor de connection string ODBC entre chaves (`;`, `=` e `}` não quebram a string)."""
    return "{" + value.replace("}", "}}") + "}"


def connection_string(
    address: str, port: int, database: str, username: str, password: str, *, encrypt: str
) -> str:
    server = f"[{address}]" if ":" in address else address  # IPv6
    parts = {
        "Server": f"tcp:{server},{port}",
        "Database": odbc_value(database),
        "UID": odbc_value(username),
        "PWD": odbc_value(password),
        "Encrypt": encrypt,
        # Como o sslmode=require do PostgreSQL: cifra sem validar o certificado (SQL Servers
        # corporativos costumam usar certificado autoassinado).
        "TrustServerCertificate": "yes",
        "ApplicationIntent": "ReadOnly",  # réplicas de leitura, quando houver
    }
    return ";".join(f"{key}={value}" for key, value in parts.items()) + ";"


class SqlServerConnector(DatabaseConnector):
    kind: ClassVar[ConnectorKind] = ConnectorKind.SQLSERVER
    label: ClassVar[str] = "SQL Server"
    default_port: ClassVar[int] = 1433
    driver_errors: ClassVar[tuple[type[Exception], ...]] = (mssql_python.Error,)
    sqlalchemy_driver: ClassVar[str] = "mssql+mssqlpython"
    # sys.objects só mostra o que o usuário tem permissão de ver.
    schemas_sql: ClassVar[str] = """
        SELECT s.name,
               SUM(CASE WHEN o.type = 'U' THEN 1 ELSE 0 END),
               SUM(CASE WHEN o.type = 'V' THEN 1 ELSE 0 END)
        FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
        WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0
        GROUP BY s.name
    """
    failure_messages: ClassVar[dict[FailureCategory, str]] = {
        FailureCategory.AUTH_FAILED: (
            "O SQL Server recusou o acesso. Confira o usuário, a senha e o nome do banco de "
            "dados (por segurança, ele não informa qual dos três está errado)."
        ),
    }

    def connect(self, address: str) -> mssql_python.Connection:
        # O driver ODBC tenta de novo até o timeout e devolve só um código de rede: um teste de
        # TCP antes dá uma resposta mais rápida e precisa (porta fechada, servidor inalcançável).
        ensure_reachable(address, self.params.port, self.connect_timeout)
        conn = self._open(address, self.ssl_mode)
        conn.timeout = self.query_timeout
        return conn

    def probe(self, address: str) -> ServerProbe:
        clock = Stopwatch()
        conn = self.connect(address)
        try:
            latency = clock.elapsed_ms()
            cur = conn.cursor()
            cur.execute(_VERSION_SQL)
            version_row = cur.fetchone()
            can_write = self._can_write(cur)
        finally:
            conn.close()

        product_version, edition = (version_row[0], version_row[1]) if version_row else (None, None)
        return ServerProbe(
            latency_ms=latency,
            server_version=server_version(
                str(product_version) if product_version else None,
                edition if isinstance(edition, int) else None,
            ),
            can_write=can_write,
        )

    def _open(self, address: str, ssl_mode: SslMode) -> mssql_python.Connection:
        p = self.params
        encrypt = "Optional" if ssl_mode == "disable" else "Mandatory"
        try:
            return mssql_python.connect(
                connection_string(
                    address, p.port, p.database, p.username, p.password, encrypt=encrypt
                ),
                autocommit=True,
                timeout=self.connect_timeout,
            )
        except mssql_python.Error as exc:
            # "Automática": se a conexão cifrada falhar (servidor antigo), tenta sem cifrar os
            # dados. A falha de TLS acontece antes do login, então não conta como tentativa de
            # senha para políticas de bloqueio.
            if ssl_mode == "prefer" and self.classify(exc) is FailureCategory.SSL_ERROR:
                return self._open(address, "disable")
            raise

    @staticmethod
    def _can_write(cur: mssql_python.Cursor) -> bool | None:
        try:
            cur.execute(_CAN_WRITE_SQL)
            row = cur.fetchone()
        except mssql_python.Error:
            return None
        return bool(row[0]) if row else None

    @classmethod
    def classify(cls, exc: Exception) -> FailureCategory:
        return classify_by_text(cls.describe(exc), _PATTERNS)

    @classmethod
    def describe(cls, exc: Exception) -> str:
        # Só a parte do SQL Server/driver ODBC ("[Microsoft][SQL Server]Login failed…").
        ddbc = getattr(exc, "ddbc_error", None)
        return str(ddbc) if ddbc else str(exc)
