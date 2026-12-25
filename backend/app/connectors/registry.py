from app.connectors.base import ConnectorKind, DatabaseConnector
from app.connectors.mysql import MariaDBConnector, MySQLConnector
from app.connectors.oracle import OracleConnector
from app.connectors.postgres import PostgresConnector
from app.connectors.sqlserver import SqlServerConnector

# Ordem de exibição na interface.
CONNECTORS: tuple[type[DatabaseConnector], ...] = (
    PostgresConnector,
    SqlServerConnector,
    OracleConnector,
    MySQLConnector,
    MariaDBConnector,
)

_BY_KIND: dict[ConnectorKind, type[DatabaseConnector]] = {c.kind: c for c in CONNECTORS}


def connector_class(kind: ConnectorKind) -> type[DatabaseConnector]:
    return _BY_KIND[kind]


def connector_label(kind: str) -> str:
    try:
        return _BY_KIND[ConnectorKind(kind)].label
    except ValueError:
        return kind
