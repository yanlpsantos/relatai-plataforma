import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.catalog.models import DESCRIPTION_MAX, LABEL_MAX
from app.connectors.discovery import LogicalType

MAX_SCHEMAS = 50


class SchemaOut(BaseModel):
    name: str
    tables: int
    views: int


class DiscoveryRequest(BaseModel):
    schemas: list[str] = Field(min_length=1, max_length=MAX_SCHEMAS)
    include_views: bool = False

    @field_validator("schemas")
    @classmethod
    def _schemas(cls, value: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(name for name in value if name))
        if not cleaned or any(len(name) > 128 for name in cleaned):
            raise ValueError("Escolha ao menos uma área (schema) válida.")
        return cleaned


class ColumnChange(BaseModel):
    column: str
    before: str
    after: str


class ChangesOut(BaseModel):
    added_tables: list[str] = []
    removed_tables: list[str] = []
    added_columns: list[str] = []
    removed_columns: list[str] = []
    changed_columns: list[ColumnChange] = []
    # Listas longas são cortadas (os totais continuam nos contadores da descoberta).
    truncated: bool = False


class DiscoveryOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    status: Literal["ok", "error"]
    schemas: list[str]
    include_views: bool
    table_count: int
    view_count: int
    column_count: int
    duration_ms: int | None
    error_category: str | None
    error_message: str | None
    error_detail: str | None
    changes: ChangesOut | None


class CuratedOut(BaseModel):
    # Nome amigável; None = usar o nome técnico.
    label: str | None
    description: str | None
    enabled: bool
    # Nome/descrição ajustados por uma pessoa: a redescoberta não mexe mais neles.
    edited: bool
    # Nome e descrição vieram de uma sugestão da IA aprovada.
    from_ai: bool = False


class TableSummaryOut(CuratedOut):
    id: uuid.UUID
    schema_name: str
    name: str
    kind: Literal["table", "view"]
    comment: str | None
    column_count: int
    removed: bool


class CatalogOut(BaseModel):
    last_discovery: DiscoveryOut | None
    tables: list[TableSummaryOut]


class ColumnOut(CuratedOut):
    id: uuid.UUID
    name: str
    position: int
    data_type: str
    logical_type: LogicalType
    nullable: bool
    primary_key: bool
    comment: str | None
    removed: bool


class ExternalLinkOut(BaseModel):
    """FK do banco para uma tabela fora do catálogo (outra área ou sem permissão)."""

    columns: list[str]
    other_schema: str
    other_table: str
    other_columns: list[str]


class LinkColumnOut(BaseModel):
    name: str
    label: str | None


class PairOut(BaseModel):
    from_column: LinkColumnOut
    to_column: LinkColumnOut


class RelationshipOut(BaseModel):
    """Ligação muitos-para-um: cada linha de `from_table` aponta para uma de `to_table`."""

    id: uuid.UUID
    origin: Literal["declared", "manual", "ai"]
    # Nome que a pessoa vê: o dado por alguém ou o automático.
    name: str
    custom_name: str | None
    enabled: bool
    # Do banco, mas a FK sumiu na última descoberta.
    removed: bool
    # Algum campo ou tabela da ligação não existe mais: ela não funciona.
    broken: bool
    # Os campos pareados têm tipos diferentes (texto com número etc.).
    type_mismatch: bool
    from_table_id: uuid.UUID
    from_table: str  # nome que a pessoa vê
    from_table_name: str  # nome técnico
    to_table_id: uuid.UUID
    to_table: str
    to_table_name: str
    pairs: list[PairOut]


class TableDetailOut(TableSummaryOut):
    columns: list[ColumnOut]
    # Ligações que saem desta tabela e que chegam nela.
    references: list[RelationshipOut]
    referenced_by: list[RelationshipOut]
    external_references: list[ExternalLinkOut]


def _clean_text(value: str | None, limit: int, what: str) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())  # uma linha só, sem espaços sobrando
    if len(value) > limit:
        raise ValueError(f"{what} pode ter no máximo {limit} caracteres.")
    return value or None


class CuratedUpdate(BaseModel):
    """Só os campos enviados mudam; `label: null` (ou vazio) volta a usar o nome técnico."""

    label: str | None = None
    description: str | None = None
    enabled: bool | None = None

    @field_validator("label")
    @classmethod
    def _label(cls, value: str | None) -> str | None:
        return _clean_text(value, LABEL_MAX, "O nome")

    @field_validator("description")
    @classmethod
    def _description(cls, value: str | None) -> str | None:
        return _clean_text(value, DESCRIPTION_MAX, "A descrição")


class ColumnUpdate(CuratedUpdate):
    id: uuid.UUID


class TableUpdate(CuratedUpdate):
    columns: list[ColumnUpdate] = Field(default=[], max_length=2000)


class PairIn(BaseModel):
    from_column: str = Field(min_length=1, max_length=128)
    to_column: str = Field(min_length=1, max_length=128)


class RelationshipCreate(BaseModel):
    from_table_id: uuid.UUID
    to_table_id: uuid.UUID
    pairs: list[PairIn] = Field(min_length=1, max_length=10)
    name: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return _clean_text(value, LABEL_MAX, "O nome")


class RelationshipUpdate(BaseModel):
    """Só os campos enviados mudam; `name: null` (ou vazio) volta ao nome automático."""

    name: str | None = None
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return _clean_text(value, LABEL_MAX, "O nome")
