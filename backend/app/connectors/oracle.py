"""Oracle Database via python-oracledb em modo *thin* (puro Python, sem Oracle Instant Client).

O modo thin atende Oracle 12.1 ou mais recente. Não suporta a criptografia nativa do Oracle
(NNE); servidores que a exigem precisam oferecer TLS (TCPS).
"""

import re
import ssl
from typing import Any, ClassVar

import oracledb

from app.connectors.base import (
    ConnectorKind,
    DatabaseConnector,
    FailureCategory,
    ServerProbe,
    SslMode,
    Stopwatch,
    classify_by_text,
)

# Pode alterar dados? privilégios "ANY TABLE", dono de tabelas, ou INSERT/UPDATE/DELETE em
# tabelas de usuários (concedido a ele, a um papel ativo ou a PUBLIC). Ignora os schemas do
# próprio Oracle, onde PUBLIC tem escrita em algumas tabelas internas (ex.: PLAN_TABLE).
_CAN_WRITE_SQL = """
SELECT
    (SELECT COUNT(*) FROM session_privs
     WHERE privilege IN ('INSERT ANY TABLE', 'UPDATE ANY TABLE', 'DELETE ANY TABLE',
                         'DROP ANY TABLE', 'ALTER ANY TABLE'))
  + (SELECT COUNT(*) FROM user_tables WHERE dropped = 'NO' AND ROWNUM = 1)
  + (SELECT COUNT(*) FROM all_tab_privs p
     WHERE p.privilege IN ('INSERT', 'UPDATE', 'DELETE')
       AND (p.grantee IN (USER, 'PUBLIC') OR p.grantee IN (SELECT role FROM session_roles))
       AND p.table_schema NOT IN (SELECT username FROM all_users WHERE oracle_maintained = 'Y')
       AND ROWNUM = 1)
FROM dual
"""

_BY_CODE: dict[str, FailureCategory] = {
    "ORA-01017": FailureCategory.AUTH_FAILED,
    "ORA-01005": FailureCategory.AUTH_FAILED,  # senha vazia
    "ORA-28000": FailureCategory.NOT_ALLOWED,  # conta bloqueada
    "ORA-28001": FailureCategory.NOT_ALLOWED,  # senha expirada
    "ORA-01045": FailureCategory.NOT_ALLOWED,  # usuário sem CREATE SESSION
    "ORA-01035": FailureCategory.NOT_ALLOWED,  # banco em modo restrito
    "ORA-12514": FailureCategory.DATABASE_NOT_FOUND,  # serviço desconhecido pelo listener
    "ORA-12505": FailureCategory.DATABASE_NOT_FOUND,  # SID desconhecido pelo listener
    "DPY-6001": FailureCategory.DATABASE_NOT_FOUND,  # idem (modo thin)
    "DPY-6003": FailureCategory.DATABASE_NOT_FOUND,  # idem (modo thin)
    "ORA-12541": FailureCategory.CONNECTION_REFUSED,  # nenhum listener na porta
    "DPY-3001": FailureCategory.UNSUPPORTED,  # criptografia nativa (NNE) exigida
    "DPY-3010": FailureCategory.UNSUPPORTED,  # versão do Oracle antiga demais para o modo thin
    "DPY-3015": FailureCategory.UNSUPPORTED,  # senha no formato antigo (10G)
}

_PATTERNS: tuple[tuple[FailureCategory, tuple[str, ...]], ...] = (
    (FailureCategory.SSL_ERROR, ("ssl", "tls", "certificate")),
    (FailureCategory.TIMEOUT, ("timed out", "timeout", "no route to host", "unreachable")),
    (FailureCategory.CONNECTION_REFUSED, ("connection refused",)),
)


def _tls_context() -> ssl.SSLContext:
    # Como o sslmode=require do PostgreSQL: cifra a conexão sem validar o certificado.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


_CODE = re.compile(r"\b(?:ORA|DPY)-\d{4,5}\b")


def error_codes(exc: Exception) -> list[str]:
    """Todos os códigos do erro, na ordem: o modo thin embrulha a causa (ex.: DPY-6005 com
    DPY-6001 "serviço não registrado" dentro)."""
    error = exc.args[0] if exc.args else None
    outer = getattr(error, "full_code", None)
    codes = [outer] if isinstance(outer, str) else []
    return codes + [code for code in _CODE.findall(str(exc)) if code not in codes]


class OracleConnector(DatabaseConnector):
    kind: ClassVar[ConnectorKind] = ConnectorKind.ORACLE
    label: ClassVar[str] = "Oracle"
    default_port: ClassVar[int] = 1521
    # TCP e TCPS são portas diferentes no listener: não existe o "automático" dos outros bancos.
    ssl_modes: ClassVar[tuple[SslMode, ...]] = ("disable", "require")
    driver_errors: ClassVar[tuple[type[Exception], ...]] = (oracledb.Error,)
    sqlalchemy_driver: ClassVar[str] = "oracle+oracledb"
    # Sem os schemas do próprio Oracle e sem a lixeira (BIN$…).
    schemas_sql: ClassVar[str] = """
        SELECT owner,
               SUM(CASE WHEN object_type = 'TABLE' THEN 1 ELSE 0 END),
               SUM(CASE WHEN object_type = 'VIEW' THEN 1 ELSE 0 END)
        FROM all_objects
        WHERE object_type IN ('TABLE', 'VIEW')
          AND object_name NOT LIKE 'BIN$%'
          AND owner NOT IN (SELECT username FROM all_users WHERE oracle_maintained = 'Y')
        GROUP BY owner
    """
    failure_messages: ClassVar[dict[FailureCategory, str]] = {
        FailureCategory.DATABASE_NOT_FOUND: (
            "O servidor não reconheceu esse nome de serviço (ou SID). Confira com o TI."
        ),
        FailureCategory.UNSUPPORTED: (
            "Este servidor Oracle usa uma configuração que o RelatAI ainda não suporta (por "
            "exemplo, criptografia nativa ou versão anterior à 12c). Mostre os detalhes ao TI."
        ),
    }

    def connect(self, address: str) -> oracledb.Connection:
        p = self.params
        target: dict[str, Any] = (
            {"sid": p.database}
            if p.options.get("oracle_identifier") == "sid"
            else {"service_name": p.database}
        )
        tls = self.ssl_mode == "require"
        conn = oracledb.connect(
            user=p.username,
            password=p.password,
            host=address,  # IP já validado (sem nova resolução de DNS)
            port=p.port,
            protocol="tcps" if tls else "tcp",
            ssl_context=_tls_context() if tls else None,
            ssl_server_dn_match=False,
            tcp_connect_timeout=float(self.connect_timeout),
            retry_count=0,
            program="RelatAI",
            **target,
        )
        conn.call_timeout = self.query_timeout * 1000
        return conn

    def probe(self, address: str) -> ServerProbe:
        clock = Stopwatch()
        conn = self.connect(address)
        try:
            latency = clock.elapsed_ms()
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                can_write = self._can_write(cur)
            version = conn.version
        finally:
            conn.close()
        return ServerProbe(
            latency_ms=latency, server_version=f"Oracle {version}", can_write=can_write
        )

    @staticmethod
    def _can_write(cur: oracledb.Cursor) -> bool | None:
        try:
            cur.execute(_CAN_WRITE_SQL)
            row = cur.fetchone()
        except oracledb.Error:
            return None
        return bool(row[0]) if row else None

    @classmethod
    def classify(cls, exc: Exception) -> FailureCategory:
        for code in error_codes(exc):
            if code in _BY_CODE:
                return _BY_CODE[code]
        return classify_by_text(str(exc), _PATTERNS)
