from typing import ClassVar

import psycopg

from app.connectors.base import (
    ConnectorKind,
    DatabaseConnector,
    FailureCategory,
    ServerProbe,
    Stopwatch,
    classify_by_text,
)

# O usuário pode alterar dados? (superusuário ou algum privilégio de escrita em tabela)
_CAN_WRITE_SQL = """
SELECT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)
    OR EXISTS (
        SELECT 1 FROM information_schema.table_privileges
        WHERE privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')
          AND table_schema NOT IN ('pg_catalog', 'information_schema')
    )
"""

_PATTERNS: tuple[tuple[FailureCategory, tuple[str, ...]], ...] = (
    (FailureCategory.AUTH_FAILED, ("password authentication failed", 'role "')),
    (FailureCategory.DATABASE_ACCESS_DENIED, ("permission denied for database",)),
    (FailureCategory.DATABASE_NOT_FOUND, ('database "',)),
    (FailureCategory.NOT_ALLOWED, ("no pg_hba.conf entry", "not permitted to log in")),
    (FailureCategory.SSL_ERROR, ("ssl",)),
    (FailureCategory.TIMEOUT, ("timeout expired", "timed out")),
    (FailureCategory.CONNECTION_REFUSED, ("connection refused",)),
    (FailureCategory.HOST_NOT_FOUND, ("could not translate host name",)),
)


def classify(message: str) -> FailureCategory:
    return classify_by_text(message, _PATTERNS)


class PostgresConnector(DatabaseConnector):
    kind: ClassVar[ConnectorKind] = ConnectorKind.POSTGRESQL
    label: ClassVar[str] = "PostgreSQL"
    default_port: ClassVar[int] = 5432
    driver_errors: ClassVar[tuple[type[Exception], ...]] = (psycopg.Error,)
    sqlalchemy_driver: ClassVar[str] = "postgresql+psycopg"
    schemas_sql: ClassVar[str] = """
        SELECT table_schema,
               COUNT(*) FILTER (WHERE table_type = 'BASE TABLE'),
               COUNT(*) FILTER (WHERE table_type = 'VIEW')
        FROM information_schema.tables
        WHERE table_schema NOT IN ('information_schema', 'pg_catalog')
          AND LEFT(table_schema, 3) <> 'pg_'
        GROUP BY table_schema
    """

    def connect(self, address: str) -> psycopg.Connection:
        p = self.params
        return psycopg.connect(
            host=p.host,
            hostaddr=address,  # conecta no IP já validado (sem nova resolução de DNS)
            port=p.port,
            dbname=p.database,
            user=p.username,
            password=p.password,
            sslmode=self.ssl_mode,
            connect_timeout=self.connect_timeout,
            application_name="RelatAI",
            # Sessão somente leitura e consultas com tempo limite, seja qual for o usuário.
            options=(
                "-c default_transaction_read_only=on"
                f" -c statement_timeout={self.query_timeout * 1000}"
            ),
        )

    def probe(self, address: str) -> ServerProbe:
        clock = Stopwatch()
        with self.connect(address) as conn:
            latency = clock.elapsed_ms()
            with conn.cursor() as cur:
                cur.execute("SHOW server_version")
                version_row = cur.fetchone()
                cur.execute(_CAN_WRITE_SQL)
                write_row = cur.fetchone()

        version = str(version_row[0]).split(" ")[0] if version_row else None
        return ServerProbe(
            latency_ms=latency,
            server_version=f"PostgreSQL {version}" if version else "PostgreSQL",
            can_write=bool(write_row[0]) if write_row else None,
        )

    @classmethod
    def classify(cls, exc: Exception) -> FailureCategory:
        return classify(str(exc))
