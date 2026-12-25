"""Nomes que as pessoas veem no catálogo: comparação e o erro de nome repetido."""

import unicodedata

from fastapi import status

from app.catalog.models import CatalogColumn, CatalogTable
from app.core.errors import AppError


class DuplicateLabelError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "duplicate_label"


def full_name(schema: str, table: str, column: str | None = None) -> str:
    return ".".join(part for part in (schema, table, column) if part)


def label_key(label: str) -> str:
    """Comparação de nomes sem acentos, maiúsculas ou espaços extras ("Salário" = "salario")."""
    text = unicodedata.normalize("NFKD", label)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def shown_name(item: CatalogTable | CatalogColumn) -> str:
    return item.label or item.name
