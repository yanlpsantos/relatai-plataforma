"""Código do relatório: 1 a 999, único na pasta (categoria ou subcategoria)."""

import uuid

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.reports.models import CODE_MAX, Report


class NoFreeCodeError(ConflictError):
    code = "no_free_code"


def in_folder(category_id: uuid.UUID | None) -> ColumnElement[bool]:
    return (
        Report.category_id.is_(None) if category_id is None else Report.category_id == category_id
    )


async def used_codes(
    session: AsyncSession, organization_id: uuid.UUID, category_id: uuid.UUID | None
) -> set[int]:
    """Códigos em uso na pasta, contando os arquivados (desarquivar não repete)."""
    return set(
        await session.scalars(
            select(Report.code).where(
                Report.organization_id == organization_id, in_folder(category_id)
            )
        )
    )


def first_free(used: set[int]) -> int:
    """O próximo livre: depois do maior em uso ou, chegando a 999, o primeiro vago."""
    after = max(used, default=0) + 1
    if after <= CODE_MAX:
        return after
    free = next((code for code in range(1, CODE_MAX + 1) if code not in used), None)
    if free is None:
        raise NoFreeCodeError(f"Todos os códigos de 001 a {CODE_MAX} desta pasta já estão em uso.")
    return free
