"""Conexão SQLAlchemy com o banco do cliente, pela mesma porta protegida do teste de conexão.

IP validado pela política de SSRF, sessão somente leitura e timeouts vêm do `connect()` de cada
conector; nada fica em pool. Erros do driver viram `ConnectorError`, já com a mensagem para leigos.
Síncrono: quem chama roda em thread.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Dialect, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.connectors.base import (
    ConnectionTestResult,
    DatabaseConnector,
    FailureCategory,
    ProbeFailure,
)
from app.connectors.network import BlockedHostError, HostNotFoundError


class ConnectorError(Exception):
    """Falha ao falar com o banco do cliente, já traduzida para a pessoa."""

    def __init__(self, result: ConnectionTestResult) -> None:
        super().__init__(result.message)
        self.category = result.category or FailureCategory.UNKNOWN
        self.message = result.message
        self.detail = result.detail


def dialect_for(connector: DatabaseConnector) -> Dialect:
    """Dialeto SQLAlchemy do conector, sem conectar (para mostrar o SQL gerado)."""
    dialect: Dialect = make_url(f"{connector.sqlalchemy_driver}://").get_dialect()()
    return dialect


@contextmanager
def open_connection(connector: DatabaseConnector) -> Iterator[Connection]:
    params = connector.params
    try:
        address = connector.network.resolve(params.host, params.port)
    except BlockedHostError as exc:
        raise ConnectorError(connector.failure(FailureCategory.BLOCKED_HOST, f"IP {exc}")) from exc
    except HostNotFoundError as exc:
        raise ConnectorError(connector.failure(FailureCategory.HOST_NOT_FOUND)) from exc

    # Cada checkout abre uma conexão nossa (IP validado, somente leitura); nada fica em pool.
    engine = create_engine(
        f"{connector.sqlalchemy_driver}://",
        creator=lambda: connector.connect(address),
        poolclass=NullPool,
    )
    try:
        with engine.connect() as conn:
            yield conn
    except ProbeFailure as exc:
        raise ConnectorError(connector.failure(exc.category, exc.detail)) from exc
    except DBAPIError as exc:
        original = exc.orig if isinstance(exc.orig, Exception) else exc
        category = connector.classify(original)
        raise ConnectorError(connector.failure(category, connector.describe(original))) from exc
    except connector.driver_errors as exc:
        category = connector.classify(exc)
        raise ConnectorError(connector.failure(category, connector.describe(exc))) from exc
    finally:
        engine.dispose()
