import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.reports.http import IssueOut
from app.reports.models import CODE_MAX, DESCRIPTION_MAX, NAME_MAX, NOTE_MAX

# Código do relatório (1 a 999); sem valor ao criar ou duplicar: o próximo livre.
Code = Annotated[int, Field(ge=1, le=CODE_MAX)]


def _one_line(value: str | None, limit: int, what: str, *, required: bool) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    if required and not value:
        raise ValueError(f"Informe {what}.")
    if len(value) > limit:
        raise ValueError(f"{what.capitalize()} pode ter no máximo {limit} caracteres.")
    return value or None


class _Named(BaseModel):
    @field_validator("name", check_fields=False)
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return _one_line(value, NAME_MAX, "o nome do relatório", required=True)

    @field_validator("description", check_fields=False)
    @classmethod
    def _description(cls, value: str | None) -> str | None:
        return _one_line(value, DESCRIPTION_MAX, "a descrição", required=False)

    @field_validator("note", check_fields=False)
    @classmethod
    def _note(cls, value: str | None) -> str | None:
        return _one_line(value, NOTE_MAX, "a observação", required=False)


class ReportCreate(_Named):
    code: Code | None = None
    name: str
    description: str | None = None
    category_id: uuid.UUID  # a pasta (subcategoria ou categoria sem subcategorias)
    definition: dict[str, Any]
    note: str | None = None


class ReportSave(_Named):
    definition: dict[str, Any]
    # Versão em que a edição se baseou: se outra pessoa salvou depois, o salvamento é recusado.
    base_version: int = Field(ge=1)
    note: str | None = None


class ReportRestore(_Named):
    version: int = Field(ge=1)
    base_version: int = Field(ge=1)
    note: str | None = None


class ReportRename(_Named):
    code: Code | None = None
    name: str | None = None
    description: str | None = None
    # Mover de pasta; só o que for enviado muda (não há “sem pasta”).
    category_id: uuid.UUID | None = None


class ReportDuplicate(_Named):
    code: Code | None = None
    name: str


class NextCodeOut(BaseModel):
    code: int


class UserRef(BaseModel):
    id: uuid.UUID
    name: str


class SourceRef(BaseModel):
    id: uuid.UUID
    name: str


class VersionOut(BaseModel):
    number: int
    source: Literal["user", "restore", "duplicate", "copilot"]
    restored_from: int | None
    note: str | None
    problem_count: int  # problemas no catálogo quando foi salva
    created_at: datetime
    created_by: UserRef | None


class ParentRef(BaseModel):
    id: uuid.UUID
    name: str


class CategoryRef(BaseModel):
    id: uuid.UUID
    name: str
    parent: ParentRef | None  # numa subcategoria: a categoria dela


class ReportSummaryOut(BaseModel):
    id: uuid.UUID
    code: int
    name: str
    description: str | None
    category: CategoryRef | None
    current_version: int
    created_at: datetime
    updated_at: datetime
    updated_by: UserRef | None
    # A versão atual tinha problemas no catálogo quando foi salva ("precisa de ajustes").
    needs_attention: bool
    data_sources: list[SourceRef]
    archived_at: datetime | None


class ReportDetailOut(ReportSummaryOut):
    version: VersionOut  # a versão aberta (a atual, salvo pedido de outra)
    definition: dict[str, Any]
    # Conferência contra o catálogo de agora: com erros, o relatório não roda até ser ajustado.
    errors: list[IssueOut]
    warnings: list[IssueOut]
    # Salvar sem nenhuma mudança não cria versão: `saved` volta falso.
    saved: bool | None = None


class ChangeOut(BaseModel):
    area: Literal["page", "parameters", "data", "layout"]
    message: str


class TechnicalChangeOut(BaseModel):
    path: str
    before: Any
    after: Any


class CompareOut(BaseModel):
    from_version: int
    to_version: int
    summary: list[ChangeOut]
    technical: list[TechnicalChangeOut]


class RunRequest(BaseModel):
    # Respostas às perguntas (datas AAAA-MM-DD, números com ponto).
    values: dict[str, Any] | None = None
    version: int | None = Field(default=None, ge=1)  # padrão: a versão atual
    debug: bool = False  # modo desenvolvedor (exige query:debug)
