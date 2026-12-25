"""Contrato comum a todos os conectores de banco (SQL Server, PostgreSQL, Oracle, MySQL…).

Conectores são síncronos (os drivers corporativos são) e rodam em thread pool; o restante da
aplicação só conhece esta interface.
"""

import socket
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Literal

from app.connectors.network import BlockedHostError, HostNotFoundError, NetworkPolicy

SslMode = Literal["prefer", "require", "disable"]


class ConnectorKind(StrEnum):
    POSTGRESQL = "postgresql"
    SQLSERVER = "sqlserver"
    ORACLE = "oracle"
    MYSQL = "mysql"
    MARIADB = "mariadb"


class FailureCategory(StrEnum):
    BLOCKED_HOST = "blocked_host"
    HOST_NOT_FOUND = "host_not_found"
    CONNECTION_REFUSED = "connection_refused"
    TIMEOUT = "timeout"
    AUTH_FAILED = "auth_failed"
    DATABASE_NOT_FOUND = "database_not_found"
    DATABASE_ACCESS_DENIED = "database_access_denied"
    NOT_ALLOWED = "not_allowed"
    SSL_ERROR = "ssl_error"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


# Mensagens para pessoas leigas; o detalhe técnico vai à parte, para o TI.
FAILURE_MESSAGES: dict[FailureCategory, str] = {
    FailureCategory.BLOCKED_HOST: "Por segurança, o RelatAI não se conecta a este endereço.",
    FailureCategory.HOST_NOT_FOUND: "Não encontramos o servidor. Confira o endereço digitado.",
    FailureCategory.CONNECTION_REFUSED: (
        "O servidor recusou a conexão. Confira a porta e se o banco de dados está ligado."
    ),
    FailureCategory.TIMEOUT: (
        "O servidor não respondeu a tempo. Confira o endereço e a porta, e se o firewall "
        "da sua empresa libera o acesso."
    ),
    FailureCategory.AUTH_FAILED: "Usuário ou senha incorretos.",
    FailureCategory.DATABASE_NOT_FOUND: "O banco de dados informado não existe nesse servidor.",
    FailureCategory.DATABASE_ACCESS_DENIED: (
        "Este usuário não tem acesso ao banco de dados informado (ou ele não existe). "
        "Confira o nome do banco com o TI."
    ),
    FailureCategory.NOT_ALLOWED: (
        "O servidor não autorizou conexões vindas do RelatAI. Peça ao TI para liberar o acesso."
    ),
    FailureCategory.SSL_ERROR: (
        "Falha na conexão segura (SSL). Tente outra opção de SSL em “Opções avançadas”."
    ),
    FailureCategory.UNSUPPORTED: (
        "O servidor usa uma configuração que o RelatAI ainda não suporta. Mostre os detalhes "
        "técnicos ao TI."
    ),
    FailureCategory.UNKNOWN: "Não foi possível conectar ao banco de dados.",
}


@dataclass(frozen=True)
class ConnectionParams:
    host: str
    port: int
    database: str
    username: str
    password: str = field(repr=False)
    options: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ConnectionTestResult:
    ok: bool
    message: str
    category: FailureCategory | None = None
    detail: str | None = None
    latency_ms: int | None = None
    server_version: str | None = None
    # True: usuário só lê; False: pode alterar dados; None: não foi possível verificar.
    read_only: bool | None = None

    @classmethod
    def failure(
        cls, category: FailureCategory, detail: str | None = None, *, message: str | None = None
    ) -> "ConnectionTestResult":
        clean = " ".join(detail.split())[:300] if detail else None
        return cls(
            ok=False,
            message=message or FAILURE_MESSAGES[category],
            category=category,
            detail=clean,
        )


@dataclass(frozen=True)
class ServerProbe:
    """O que o conector descobriu ao se conectar com sucesso."""

    latency_ms: int
    server_version: str | None
    can_write: bool | None


class ProbeFailure(Exception):
    """Falha detectada pelo próprio conector (não pelo driver), já categorizada."""

    def __init__(self, category: FailureCategory, detail: str | None = None) -> None:
        super().__init__(detail)
        self.category = category
        self.detail = detail


def classify_by_text(
    message: str, patterns: tuple[tuple[FailureCategory, tuple[str, ...]], ...]
) -> FailureCategory:
    """Primeira categoria cujo trecho aparece na mensagem (a ordem dos padrões importa)."""
    lowered = message.lower()
    for category, needles in patterns:
        if any(needle in lowered for needle in needles):
            return category
    return FailureCategory.UNKNOWN


def ensure_reachable(address: str, port: int, timeout: float) -> None:
    """Abre e fecha uma conexão TCP: distingue porta fechada de servidor inalcançável."""
    try:
        socket.create_connection((address, port), timeout=timeout).close()
    except ConnectionRefusedError as exc:
        raise ProbeFailure(FailureCategory.CONNECTION_REFUSED, str(exc)) from exc
    except TimeoutError as exc:
        raise ProbeFailure(FailureCategory.TIMEOUT, "Tempo esgotado ao abrir a conexão.") from exc
    except OSError as exc:  # sem rota, rede inalcançável…
        raise ProbeFailure(FailureCategory.TIMEOUT, str(exc)) from exc


class Stopwatch:
    def __init__(self) -> None:
        self._started = time.perf_counter()

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)


class DatabaseConnector(ABC):
    kind: ClassVar[ConnectorKind]
    label: ClassVar[str]
    default_port: ClassVar[int]
    # Opções de conexão segura aceitas; a primeira é o padrão.
    ssl_modes: ClassVar[tuple[SslMode, ...]] = ("prefer", "require", "disable")
    # Exceções do driver que viram falha amigável no teste de conexão.
    driver_errors: ClassVar[tuple[type[Exception], ...]]
    # Mensagens específicas deste banco (ex.: Oracle fala em "serviço", não em "banco").
    failure_messages: ClassVar[Mapping[FailureCategory, str]] = {}
    # Dialeto do SQLAlchemy usado para ler a estrutura e montar as consultas.
    sqlalchemy_driver: ClassVar[str]
    # Schemas visíveis ao usuário, sem os do próprio banco: (nome, nº de tabelas, nº de visões).
    schemas_sql: ClassVar[str]

    def __init__(
        self,
        params: ConnectionParams,
        *,
        network: NetworkPolicy,
        connect_timeout: int,
        query_timeout: int = 10,
    ) -> None:
        self.params = params
        self.network = network
        self.connect_timeout = connect_timeout
        self.query_timeout = query_timeout

    @property
    def ssl_mode(self) -> SslMode:
        mode = self.params.options.get("ssl_mode")
        return next((m for m in self.ssl_modes if m == mode), self.ssl_modes[0])

    def test_connection(self) -> ConnectionTestResult:
        """Conecta, identifica o servidor e verifica se o usuário é somente leitura."""
        try:
            address = self.network.resolve(self.params.host, self.params.port)
        except BlockedHostError as exc:
            return self.failure(FailureCategory.BLOCKED_HOST, f"IP {exc}")
        except HostNotFoundError:
            return self.failure(FailureCategory.HOST_NOT_FOUND)

        try:
            probe = self.probe(address)
        except ProbeFailure as exc:
            return self.failure(exc.category, exc.detail)
        except self.driver_errors as exc:
            return self.failure(self.classify(exc), self.describe(exc))

        return ConnectionTestResult(
            ok=True,
            message="Conexão bem-sucedida.",
            latency_ms=probe.latency_ms,
            server_version=probe.server_version,
            read_only=None if probe.can_write is None else not probe.can_write,
        )

    @abstractmethod
    def connect(self, address: str) -> Any:
        """Conexão DBAPI no IP já validado (`address`): sessão somente leitura e timeouts."""

    @abstractmethod
    def probe(self, address: str) -> ServerProbe:
        """Conecta, mede a latência, identifica o servidor e verifica se o usuário escreve."""

    @classmethod
    @abstractmethod
    def classify(cls, exc: Exception) -> FailureCategory:
        """Traduz um erro do driver numa categoria amigável."""

    @classmethod
    def describe(cls, exc: Exception) -> str:
        """Texto técnico do erro, para o TI."""
        return str(exc)

    def failure(self, category: FailureCategory, detail: str | None = None) -> ConnectionTestResult:
        return ConnectionTestResult.failure(
            category, detail, message=self.failure_messages.get(category)
        )
