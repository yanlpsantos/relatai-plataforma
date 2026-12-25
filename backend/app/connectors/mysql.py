"""MySQL e MariaDB (mesmo protocolo e driver: PyMySQL, puro Python)."""

import re
import ssl
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, ClassVar

import pymysql
from pymysql.connections import Connection
from pymysql.constants import CLIENT
from pymysql.cursors import Cursor

from app.connectors.base import (
    ConnectorKind,
    DatabaseConnector,
    FailureCategory,
    ProbeFailure,
    ServerProbe,
    Stopwatch,
    classify_by_text,
)

# Privilégios que permitem alterar dados (em qualquer nível: global, banco, tabela ou coluna).
_WRITE_PRIVILEGES = frozenset(
    {"INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "ALL", "ALL PRIVILEGES"}
)
_GRANT = re.compile(r"^GRANT (?P<privileges>.+?) ON ", re.IGNORECASE)

_BY_CODE: dict[int, FailureCategory] = {
    1044: FailureCategory.DATABASE_ACCESS_DENIED,  # sem acesso ao banco (ou ele não existe)
    1045: FailureCategory.AUTH_FAILED,
    1049: FailureCategory.DATABASE_NOT_FOUND,
    1130: FailureCategory.NOT_ALLOWED,  # "Host '…' is not allowed to connect"
    1820: FailureCategory.NOT_ALLOWED,  # senha precisa ser trocada
    1862: FailureCategory.NOT_ALLOWED,  # senha expirada
    3118: FailureCategory.NOT_ALLOWED,  # conta bloqueada (MySQL)
    4151: FailureCategory.NOT_ALLOWED,  # conta bloqueada (MariaDB)
    3159: FailureCategory.SSL_ERROR,  # servidor exige conexão segura
    1251: FailureCategory.UNSUPPORTED,  # protocolo de autenticação antigo
    2059: FailureCategory.UNSUPPORTED,  # plugin de autenticação não suportado
}

_PATTERNS: tuple[tuple[FailureCategory, tuple[str, ...]], ...] = (
    (FailureCategory.SSL_ERROR, ("ssl", "tls", "secure transport")),
    (FailureCategory.TIMEOUT, ("timed out", "timeout", "no route to host", "unreachable")),
    (FailureCategory.CONNECTION_REFUSED, ("connection refused",)),
)


def _tls_context() -> ssl.SSLContext:
    # Como o sslmode=require do PostgreSQL: cifra a conexão sem validar o certificado.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


if TYPE_CHECKING:
    _BaseConnection = Connection[Cursor]
else:
    _BaseConnection = Connection  # em tempo de execução a classe não é genérica


class _Connection(_BaseConnection):
    """Não envia as credenciais se a conexão segura é obrigatória e o servidor não a oferece.

    O PyMySQL, sozinho, seguiria sem TLS nesse caso.
    """

    tls_required = False
    server_capabilities: int  # preenchido pelo PyMySQL ao ler o cumprimento do servidor

    # Método interno do PyMySQL (fora dos stubs): roda entre o cumprimento e o envio da senha.
    def _request_authentication(self) -> None:
        if self.tls_required and not self.server_capabilities & CLIENT.SSL:
            raise ProbeFailure(
                FailureCategory.SSL_ERROR, "O servidor não oferece conexão segura (TLS)."
            )
        super()._request_authentication()  # type: ignore[misc]


def server_version(raw: str) -> str:
    # MariaDB anterior à 11 se anuncia como "5.5.5-10.x", por compatibilidade com clientes antigos.
    raw = raw.removeprefix("5.5.5-")
    product = "MariaDB" if "mariadb" in raw.lower() else "MySQL"
    return f"{product} {raw.split('-')[0]}"


def grants_allow_writes(grants: Iterable[str]) -> bool:
    """Lê a saída de `SHOW GRANTS`, que já inclui o que vem dos papéis (roles) ativos.

    O information_schema não serve: só mostra o que foi concedido diretamente ao usuário.
    """
    for line in grants:
        match = _GRANT.match(line)
        if not match:
            continue  # ex.: "GRANT `papel` TO …" (concessão de papel, sem privilégios)
        # Privilégios de coluna vêm como "UPDATE (`a`, `b`)": o que importa é o nome.
        privileges = re.sub(r"\([^)]*\)", "", match["privileges"])
        if any(p.strip().upper() in _WRITE_PRIVILEGES for p in privileges.split(",")):
            return True
    return False


class MySQLConnector(DatabaseConnector):
    kind: ClassVar[ConnectorKind] = ConnectorKind.MYSQL
    label: ClassVar[str] = "MySQL"
    default_port: ClassVar[int] = 3306
    driver_errors: ClassVar[tuple[type[Exception], ...]] = (pymysql.MySQLError,)
    # O dialeto "mysql" reconhece MariaDB sozinho (o "mariadb" recusaria um servidor MySQL).
    sqlalchemy_driver: ClassVar[str] = "mysql+pymysql"
    # No MySQL, "schema" é o próprio banco informado na conexão.
    schemas_sql: ClassVar[str] = """
        SELECT DATABASE(),
               COALESCE(SUM(TABLE_TYPE = 'BASE TABLE'), 0),
               COALESCE(SUM(TABLE_TYPE = 'VIEW'), 0)
        FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = DATABASE()
    """

    def connect(self, address: str) -> _Connection:
        p = self.params
        options: dict[str, Any] = {}
        if self.ssl_mode == "disable":
            options["ssl_disabled"] = True
        else:
            options["ssl"] = _tls_context()  # usado se o servidor oferecer TLS

        conn = _Connection(
            host=address,  # IP já validado (sem nova resolução de DNS)
            port=p.port,
            user=p.username,
            password=p.password,
            database=p.database,
            charset="utf8mb4",
            connect_timeout=self.connect_timeout,
            read_timeout=self.query_timeout,
            write_timeout=self.query_timeout,
            local_infile=False,
            program_name="RelatAI",
            init_command="SET SESSION TRANSACTION READ ONLY",
            defer_connect=True,
            **options,
        )
        conn.tls_required = self.ssl_mode == "require"
        conn.connect()
        return conn

    def probe(self, address: str) -> ServerProbe:
        clock = Stopwatch()
        conn = self.connect(address)
        try:
            latency = clock.elapsed_ms()
            with conn.cursor() as cur:
                can_write = self._can_write(cur)
            version = server_version(str(conn.get_server_info()))  # type: ignore[no-untyped-call]
        finally:
            if conn.open:
                conn.close()
        return ServerProbe(latency_ms=latency, server_version=version, can_write=can_write)

    @staticmethod
    def _can_write(cur: Cursor) -> bool | None:
        try:
            cur.execute("SHOW GRANTS")
            rows = cur.fetchall()
        except pymysql.MySQLError:
            return None
        return grants_allow_writes(str(row[0]) for row in rows)

    @classmethod
    def classify(cls, exc: Exception) -> FailureCategory:
        code = exc.args[0] if exc.args else None
        if isinstance(code, int) and code in _BY_CODE:
            return _BY_CODE[code]
        return classify_by_text(str(exc), _PATTERNS)

    @classmethod
    def describe(cls, exc: Exception) -> str:
        if len(exc.args) >= 2:
            return f"Erro {exc.args[0]}: {exc.args[1]}"
        return str(exc)


class MariaDBConnector(MySQLConnector):
    kind: ClassVar[ConnectorKind] = ConnectorKind.MARIADB
    label: ClassVar[str] = "MariaDB"
