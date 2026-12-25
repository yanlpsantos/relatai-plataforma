"""O que as rotas de relatório compartilham: leitura do corpo (com limite) e formatos comuns."""

import json
from typing import Any

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

from app.core.errors import AppError
from app.reports.validation import Issue

# Um relatório grande tem dezenas de KB; o limite só barra abuso.
MAX_DEFINITION_BYTES = 1_000_000


class IssueOut(BaseModel):
    path: str  # lugar no documento, ex.: data.datasets[0].filter.items[1].value
    message: str


def issues_out(issues: list[Issue]) -> list[IssueOut]:
    return [IssueOut(path=issue.path, message=issue.message) for issue in issues]


class DefinitionTooLargeError(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "definition_too_large"
    message = "O documento do relatório é grande demais."


class InvalidJsonError(AppError):
    code = "invalid_json"
    message = "O documento do relatório não é um JSON válido."


async def read_json(request: Request) -> Any:
    """Corpo JSON até 1 MB (o limite vale antes de interpretar)."""
    body = await request.body()
    if len(body) > MAX_DEFINITION_BYTES:
        raise DefinitionTooLargeError
    try:
        return json.loads(body)
    except ValueError as exc:
        raise InvalidJsonError from exc


async def read_body[T: BaseModel](request: Request, model: type[T]) -> T:
    """Corpo JSON validado por um modelo Pydantic (erros no formato padrão de validação)."""
    payload = await read_json(request)
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
