import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.reports.definition import RelativeDateKind

Frequency = Literal["daily", "weekly", "monthly"]
Format = Literal["pdf", "excel"]
TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


class Answer(BaseModel):
    """Resposta fixa (`value`, no formato da API) ou data relativa (`relative`)."""

    value: Any = None
    relative: RelativeDateKind | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.relative is None) == (self.value is None):
            raise ValueError("Informe a resposta fixa ou a data relativa (uma das duas).")
        return self

    def stored(self) -> dict[str, Any]:
        return {"relative": self.relative} if self.relative else {"value": self.value}


class When(BaseModel):
    frequency: Frequency
    weekdays: list[int] = Field(default=[], max_length=7)
    month_day: int | None = Field(default=None, ge=1, le=31)
    time_of_day: str = Field(pattern=TIME_PATTERN)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if any(not 0 <= d <= 6 for d in self.weekdays) or len(set(self.weekdays)) != len(
            self.weekdays
        ):
            raise ValueError("Dias da semana inválidos.")
        if self.frequency == "weekly" and not self.weekdays:
            raise ValueError("Escolha pelo menos um dia da semana.")
        if self.frequency == "monthly" and self.month_day is None:
            raise ValueError("Escolha o dia do mês.")
        if self.frequency != "weekly":
            self.weekdays = []
        else:
            self.weekdays = sorted(self.weekdays)
        if self.frequency != "monthly":
            self.month_day = None
        return self


class ScheduleIn(When):
    report_id: uuid.UUID
    formats: list[Format] = Field(min_length=1, max_length=2)
    answers: dict[str, Answer] = Field(default={}, max_length=20)
    # O e-mail: destinatários (conferidos no serviço), assunto e texto com campos automáticos.
    recipients: list[str] = Field(default=[], max_length=50)
    subject: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=4000)
    empty_behavior: Literal["send", "skip"] = "send"

    @model_validator(mode="after")
    def _formats(self) -> Self:
        self.formats = [f for f in ("pdf", "excel") if f in self.formats]
        return self


class PreviewOut(BaseModel):
    description: str
    next_runs: list[datetime]


class ReportRef(BaseModel):
    id: uuid.UUID
    code: int
    name: str
    folder: str | None


class PersonRef(BaseModel):
    id: uuid.UUID
    full_name: str


class LastRun(BaseModel):
    # queued | running | sending | sent | skipped | failed | email_failed (ver `run_view`).
    status: str
    at: datetime | None
    error: str | None


class Run(BaseModel):
    """Uma execução do agendamento (o histórico)."""

    id: uuid.UUID
    at: datetime
    manual: bool
    # queued | running | sent | sending | skipped | failed | email_failed
    status: str
    detail: str | None
    recipients: int


class ScheduleOut(BaseModel):
    id: uuid.UUID
    report: ReportRef
    frequency: Frequency
    weekdays: list[int]
    month_day: int | None
    time_of_day: str
    description: str
    formats: list[Format]
    answers: dict[str, dict[str, Any]]
    recipients: list[str]
    subject: str
    body: str
    empty_behavior: Literal["send", "skip"]
    active: bool
    paused_reason: str | None
    next_run_at: datetime | None
    last_run: LastRun | None
    created_by: PersonRef | None
    can_edit: bool
