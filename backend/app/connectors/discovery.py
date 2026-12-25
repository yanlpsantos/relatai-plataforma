"""Leitura da estrutura (tabelas, colunas, chaves e ligações) de um banco do cliente.

Só metadados: nenhuma linha de dados é lida. Usa o *inspector* do SQLAlchemy, com os métodos em
lote (`get_multi_*`), sobre a mesma conexão protegida do teste de conexão (IP validado, sessão
somente leitura, timeouts). Síncrono: o serviço roda em thread.
"""

from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import inspect
from sqlalchemy import types as sqltypes
from sqlalchemy.engine.interfaces import (
    Dialect,
    ReflectedColumn,
    ReflectedForeignKeyConstraint,
    ReflectedPrimaryKeyConstraint,
)
from sqlalchemy.engine.reflection import Inspector, ObjectKind

from app.connectors.base import DatabaseConnector
from app.connectors.session import open_connection

# Tabelas por consulta de estrutura (o Oracle aceita até 1.000 itens num IN, o SQL Server 2.100
# parâmetros por consulta).
REFLECT_BATCH = 500

LogicalType = Literal[
    "text", "integer", "decimal", "date", "datetime", "time", "boolean", "binary", "other"
]
ObjectType = Literal["table", "view"]


class TooManyObjectsError(Exception):
    def __init__(self, found: int, limit: int) -> None:
        super().__init__(f"{found} objetos (limite {limit})")
        self.found = found
        self.limit = limit


@dataclass(frozen=True)
class SchemaSummary:
    name: str
    tables: int
    views: int


@dataclass(frozen=True)
class DiscoveredColumn:
    name: str
    position: int
    data_type: str
    logical_type: LogicalType
    nullable: bool
    primary_key: bool
    comment: str | None


@dataclass(frozen=True)
class DiscoveredForeignKey:
    name: str | None
    columns: tuple[str, ...]
    referred_schema: str
    referred_table: str
    referred_columns: tuple[str, ...]


@dataclass(frozen=True)
class DiscoveredTable:
    schema: str
    name: str
    kind: ObjectType
    comment: str | None
    columns: tuple[DiscoveredColumn, ...]
    foreign_keys: tuple[DiscoveredForeignKey, ...]


def list_schemas(connector: DatabaseConnector) -> list[SchemaSummary]:
    """Schemas com ao menos uma tabela ou visão que o usuário consegue ver."""
    with open_connection(connector) as conn:
        rows = conn.exec_driver_sql(connector.schemas_sql).all()
        dialect = conn.dialect
    summaries = [
        SchemaSummary(_name(dialect, str(row[0])), int(row[1] or 0), int(row[2] or 0))
        for row in rows
        if row[0] is not None and (row[1] or row[2])
    ]
    return sorted(summaries, key=lambda s: s.name.lower())


def discover(
    connector: DatabaseConnector,
    schemas: list[str],
    *,
    include_views: bool,
    max_objects: int,
) -> list[DiscoveredTable]:
    kind = ObjectKind.TABLE | ObjectKind.VIEW if include_views else ObjectKind.TABLE
    with open_connection(connector) as conn:
        inspector = inspect(conn)
        names = {schema: _object_names(inspector, schema, include_views) for schema in schemas}
        found = sum(len(tables) + len(views) for tables, views in names.values())
        if found > max_objects:
            raise TooManyObjectsError(found, max_objects)

        discovered: list[DiscoveredTable] = []
        for schema in schemas:
            tables, views = names[schema]
            if not tables and not views:
                continue
            columns: dict[Any, list[ReflectedColumn]] = {}
            primary_keys: dict[Any, ReflectedPrimaryKeyConstraint] = {}
            foreign_keys: dict[Any, list[ReflectedForeignKeyConstraint]] = {}
            comments: dict[Any, str | None] = {}
            # Em lotes: o SQLAlchemy põe um parâmetro por tabela na consulta, e o SQL Server
            # aceita no máximo 2.100 (um ERP pode ter milhares de tabelas num só schema).
            ordered = sorted(tables | views)
            for start in range(0, len(ordered), REFLECT_BATCH):
                batch = ordered[start : start + REFLECT_BATCH]
                columns.update(
                    inspector.get_multi_columns(schema=schema, kind=kind, filter_names=batch)
                )
                primary_keys.update(
                    inspector.get_multi_pk_constraint(schema=schema, kind=kind, filter_names=batch)
                )
                foreign_keys.update(
                    inspector.get_multi_foreign_keys(
                        schema=schema, kind=ObjectKind.TABLE, filter_names=batch
                    )
                )
                comments.update(_table_comments(inspector, schema, kind, batch))
            for key, table_columns in columns.items():
                name = key[1]
                pk_constraint = primary_keys.get(key)
                pk = set(pk_constraint["constrained_columns"] if pk_constraint else [])
                discovered.append(
                    DiscoveredTable(
                        schema=schema,
                        name=name,
                        kind="view" if name in views else "table",
                        comment=_clean(comments.get(key)),
                        columns=tuple(
                            _column(conn.dialect, index, column, pk)
                            for index, column in enumerate(table_columns, start=1)
                        ),
                        foreign_keys=tuple(
                            _foreign_key(fk, schema) for fk in foreign_keys.get(key, [])
                        ),
                    )
                )
    return sorted(discovered, key=lambda t: (t.schema.lower(), t.name.lower()))


# --- Auxiliares ------------------------------------------------------------------------------


def _name(dialect: Dialect, raw: str) -> str:
    # Nomes no formato do SQLAlchemy (ex.: Oracle "HR" → "hr"), iguais aos do inspector.
    return dialect.normalize_name(raw) if hasattr(dialect, "normalize_name") else raw


def _object_names(
    inspector: Inspector, schema: str, include_views: bool
) -> tuple[set[str], set[str]]:
    tables = set(inspector.get_table_names(schema=schema))
    views = set(inspector.get_view_names(schema=schema)) if include_views else set()
    return tables, views


def _table_comments(
    inspector: Inspector, schema: str, kind: ObjectKind, names: list[str]
) -> dict[Any, str | None]:
    try:
        comments = inspector.get_multi_table_comment(schema=schema, kind=kind, filter_names=names)
    except NotImplementedError:
        return {}
    return {key: value.get("text") for key, value in comments.items()}


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    text = " ".join(text.split())
    return text[:500] or None


def _column(
    dialect: Dialect, position: int, column: ReflectedColumn, primary_key: set[str]
) -> DiscoveredColumn:
    type_ = column["type"]
    return DiscoveredColumn(
        name=column["name"],
        position=position,
        data_type=_type_name(dialect, type_),
        logical_type=logical_type(dialect.name, type_),
        nullable=bool(column.get("nullable", True)),
        primary_key=column["name"] in primary_key,
        comment=_clean(column.get("comment")),
    )


def _foreign_key(fk: ReflectedForeignKeyConstraint, schema: str) -> DiscoveredForeignKey:
    return DiscoveredForeignKey(
        name=fk.get("name"),
        columns=tuple(fk["constrained_columns"]),
        referred_schema=fk.get("referred_schema") or schema,
        referred_table=fk["referred_table"],
        referred_columns=tuple(fk["referred_columns"]),
    )


def _type_name(dialect: Dialect, type_: sqltypes.TypeEngine[Any]) -> str:
    try:
        name = type_.compile(dialect=dialect)
    except Exception:  # tipos exóticos que o dialeto não sabe escrever de volta
        name = type(type_).__name__
    return name.split(" COLLATE ")[0][:120]  # a collation é detalhe de ordenação, não de tipo


def logical_type(dialect_name: str, type_: sqltypes.TypeEngine[Any]) -> LogicalType:
    """Tipo físico → tipo simples, igual para todos os bancos (é o que a interface mostra)."""
    # DATE do Oracle guarda hora também, mas na prática (e nos sistemas de RH) é uma data.
    if dialect_name == "oracle" and type(type_).__name__ == "DATE":
        return "date"
    if isinstance(type_, sqltypes.Boolean):
        return "boolean"
    # Antes de Integer: o NUMBER do Oracle é as duas coisas, e quem decide é a escala.
    if isinstance(type_, sqltypes.Numeric):
        if isinstance(type_, sqltypes.Float):
            return "decimal"
        return "integer" if type_.scale == 0 else "decimal"  # NUMBER(10) → inteiro
    if isinstance(type_, sqltypes.Integer):
        return "integer"
    if isinstance(type_, sqltypes.DateTime):
        return "datetime"
    if isinstance(type_, sqltypes.Date):
        return "date"
    if isinstance(type_, sqltypes.Time):
        return "time"
    if isinstance(type_, sqltypes.String | sqltypes.Uuid | sqltypes.Enum):
        return "text"
    if isinstance(type_, sqltypes._Binary):
        return "binary"
    return "other"
