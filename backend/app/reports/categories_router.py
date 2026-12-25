"""Rotas das categorias de relatórios.

Ver a lista (o menu) exige `report:run`; incluir, renomear, reordenar e remover, `report:delete`
(quem cuida da organização dos relatórios). Mover um relatório de categoria é pelo
`PATCH /reports/{id}` (`report:edit`).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import Client, DbSession, Principal, require_permission
from app.permissions.catalog import Permission
from app.reports.categories import (
    CategoriesOut,
    CategoryCreate,
    CategoryName,
    CategoryOrder,
    CategoryService,
    RemovalOut,
)
from app.reports.http import read_body

router = APIRouter(prefix="/report-categories", tags=["reports"])

Reader = Annotated[Principal, Depends(require_permission(Permission.REPORT_RUN))]
Organizer = Annotated[Principal, Depends(require_permission(Permission.REPORT_DELETE))]


def _service(principal: Principal, session: DbSession, client: Client) -> CategoryService:
    return CategoryService(session, principal.user, client)


@router.get("", response_model=CategoriesOut)
async def list_categories(principal: Reader, session: DbSession, client: Client) -> CategoriesOut:
    """As categorias na ordem do menu, com quantos relatórios ativos há em cada uma."""
    return await _service(principal, session, client).overview()


@router.post("", response_model=CategoriesOut)
async def create_category(
    request: Request, principal: Organizer, session: DbSession, client: Client
) -> CategoriesOut:
    """Inclui uma categoria ou, com `parent_id`, uma subcategoria dela."""
    body = await read_body(request, CategoryCreate)
    return await _service(principal, session, client).create(body.name, body.parent_id)


@router.patch("/{category_id}", response_model=CategoriesOut)
async def rename_category(
    category_id: uuid.UUID,
    request: Request,
    principal: Organizer,
    session: DbSession,
    client: Client,
) -> CategoriesOut:
    body = await read_body(request, CategoryName)
    return await _service(principal, session, client).rename(category_id, body.name)


@router.put("/order", response_model=CategoriesOut)
async def reorder_categories(
    request: Request, principal: Organizer, session: DbSession, client: Client
) -> CategoriesOut:
    """Nova ordem do menu: as categorias (ou as subcategorias de `parent_id`), todas uma vez."""
    body = await read_body(request, CategoryOrder)
    return await _service(principal, session, client).reorder(body.ids, body.parent_id)


@router.get("/{category_id}/removal", response_model=RemovalOut)
async def removal_preview(
    category_id: uuid.UUID, principal: Organizer, session: DbSession, client: Client
) -> RemovalOut:
    """Antes de remover: quantos relatórios mudam de pasta e quantos recebem outro código."""
    return await _service(principal, session, client).removal(category_id)


@router.delete("/{category_id}", response_model=CategoriesOut)
async def remove_category(
    category_id: uuid.UUID, principal: Organizer, session: DbSession, client: Client
) -> CategoriesOut:
    """Remove a pasta (com as subcategorias dela) só se estiver vazia, contando os arquivados."""
    return await _service(principal, session, client).remove(category_id)
