"""Categorias (pastas) de relatórios: Cadastros, Colaborador › Documentos…

- Da organização, em dois níveis: categoria e subcategoria. Todo relatório fica numa pasta: numa
  subcategoria ou, se a categoria não tiver subcategorias, direto nela.
- Toda organização nova começa com a lista sugerida de RH; dá para incluir, renomear, reordenar e
  remover. Só se remove pasta vazia (contando os arquivados): nada é apagado sem querer.
- Nome único entre as irmãs (sem acentos nem maiúsculas).
"""

import uuid
from typing import Any

from fastapi import status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.naming import label_key
from app.core.errors import AppError, ConflictError, NotFoundError
from app.reports.models import CATEGORY_NAME_MAX, Report, ReportCategory
from app.users.models import User

# A lista sugerida de RH (a mesma das migrações 0010, 0012, 0013 e 0014): as categorias do primeiro
# nível e as subcategorias delas. O que é do colaborador fica em “Colaborador”; o que é da folha,
# em “Folha de pagamento”.
DEFAULT_CATEGORIES = [
    "Cadastros",
    "Colaborador",
    "Folha de pagamento",
    "Sindical",
    "Obrigações legais (eSocial, CAGED, RAIS, DIRF)",
    "Anuais",
    "Gerenciais",
    "Modelos gerais",
]
DEFAULT_SUBCATEGORIES = {
    "Cadastros": [
        "Empresas e filiais",
        "Cargos",
        "Departamentos e centros de custo",
        "Sindicatos",
        "Escalas e horários",
        "Eventos (verbas)",
        "Bancos e agências",
    ],
    "Colaborador": [
        "Admissão",
        "Documentos",
        "Históricos",
        "Salários",
        "Férias",
        "Benefícios",
        "Cartão ponto",
        "Rescisão",
    ],
    "Folha de pagamento": [
        "Lançamentos",
        "Provisões",
        "Encargos (INSS, FGTS, IRRF)",
        "Contabilização",
        "Bancários",
    ],
}
MAX_CATEGORIES = 100  # por nível: categorias da organização ou subcategorias de uma categoria


async def add_default_categories(session: AsyncSession, organization_id: uuid.UUID) -> None:
    """A lista sugerida de RH para uma organização nova."""
    for index, name in enumerate(DEFAULT_CATEGORIES):
        category = ReportCategory(
            id=uuid.uuid4(),
            organization_id=organization_id,
            name=name,
            name_key=label_key(name),
            position=index,
        )
        session.add(category)
        session.add_all(
            ReportCategory(
                organization_id=organization_id,
                parent_id=category.id,
                name=child,
                name_key=label_key(child),
                position=position,
            )
            for position, child in enumerate(DEFAULT_SUBCATEGORIES.get(name, []))
        )
    await session.flush()


class CategoryName(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Informe o nome da categoria.")
        if len(value) > CATEGORY_NAME_MAX:
            raise ValueError(f"O nome pode ter no máximo {CATEGORY_NAME_MAX} caracteres.")
        return value


class CategoryCreate(CategoryName):
    parent_id: uuid.UUID | None = None  # com valor: subcategoria desta categoria


class CategoryOrder(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=MAX_CATEGORIES)
    parent_id: uuid.UUID | None = None  # sem valor: as categorias; com valor: as subcategorias


class SubcategoryOut(BaseModel):
    id: uuid.UUID
    name: str
    report_count: int  # relatórios ativos (não arquivados)


class CategoryOut(SubcategoryOut):
    # `report_count` conta só os que estão direto na categoria (sem os das subcategorias).
    subcategories: list[SubcategoryOut]


class CategoriesOut(BaseModel):
    categories: list[CategoryOut]  # na ordem do menu


class RemovalOut(BaseModel):
    """Antes de remover: a pasta só sai vazia (nada é apagado sem querer)."""

    reports: int  # em uso, nela e nas subcategorias dela
    archived: int  # arquivados, idem


class FolderNotEmptyError(ConflictError):
    code = "folder_not_empty"


class DuplicateCategoryError(ConflictError):
    code = "duplicate_category"


class InvalidCategoriesError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_categories"


class CategoryService:
    def __init__(self, session: AsyncSession, user: User, client: ClientInfo) -> None:
        self.session = session
        self.user = user
        self.organization_id = user.organization_id
        self.client = client

    async def overview(self) -> CategoriesOut:
        rows = await self.session.execute(
            select(Report.category_id, func.count())
            .where(Report.organization_id == self.organization_id, Report.archived_at.is_(None))
            .group_by(Report.category_id)
        )
        counts: dict[uuid.UUID | None, int] = {category: count for category, count in rows}
        everything = await self._all()

        def sub(c: ReportCategory) -> SubcategoryOut:
            return SubcategoryOut(id=c.id, name=c.name, report_count=counts.get(c.id, 0))

        return CategoriesOut(
            categories=[
                CategoryOut(
                    **sub(c).model_dump(),
                    subcategories=[sub(s) for s in everything if s.parent_id == c.id],
                )
                for c in everything
                if c.parent_id is None
            ],
        )

    async def get(self, category_id: uuid.UUID) -> ReportCategory:
        category = await self.session.scalar(
            select(ReportCategory).where(
                ReportCategory.id == category_id,
                ReportCategory.organization_id == self.organization_id,
            )
        )
        if category is None:
            raise NotFoundError("Esta categoria não existe.")
        return category

    async def create(self, name: str, parent_id: uuid.UUID | None = None) -> CategoriesOut:
        parent = await self.get(parent_id) if parent_id else None
        if parent is not None and parent.parent_id is not None:
            raise InvalidCategoriesError(
                "Subcategorias ficam só um nível abaixo da categoria (não dentro de outra)."
            )
        siblings = await self._siblings(parent_id)
        if len(siblings) >= MAX_CATEGORIES:
            what = "subcategorias por categoria" if parent else "categorias"
            raise InvalidCategoriesError(f"O limite é de {MAX_CATEGORIES} {what}.")
        await self._ensure_free(name, parent)
        category = ReportCategory(
            organization_id=self.organization_id,
            parent_id=parent_id,
            name=name,
            name_key=label_key(name),
            position=max((c.position for c in siblings), default=-1) + 1,
        )
        self.session.add(category)
        await self._flush()
        await self._audit(
            "report_category.created", category, {"parent": parent.name if parent else None}
        )
        await self.session.commit()
        return await self.overview()

    async def rename(self, category_id: uuid.UUID, name: str) -> CategoriesOut:
        category = await self.get(category_id)
        if name != category.name:
            if label_key(name) != category.name_key:
                parent = await self.get(category.parent_id) if category.parent_id else None
                await self._ensure_free(name, parent)
            before = category.name
            category.name, category.name_key = name, label_key(name)
            await self._flush()
            await self._audit("report_category.renamed", category, {"before": before})
            await self.session.commit()
        return await self.overview()

    async def reorder(
        self, ids: list[uuid.UUID], parent_id: uuid.UUID | None = None
    ) -> CategoriesOut:
        """Nova ordem das categorias ou, com `parent_id`, das subcategorias de uma categoria."""
        if parent_id is not None:
            await self.get(parent_id)
        categories = {c.id: c for c in await self._siblings(parent_id)}
        if sorted(ids) != sorted(categories):
            raise InvalidCategoriesError("Envie todas as irmãs, cada uma uma vez.")
        for position, category_id in enumerate(ids):
            categories[category_id].position = position
        await self.session.flush()
        await record_event(
            self.session,
            action="report_category.reordered",
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="report_category",
            resource_id=str(parent_id) if parent_id else None,
            client=self.client,
            details={},
        )
        await self.session.commit()
        return await self.overview()

    async def remove(self, category_id: uuid.UUID) -> CategoriesOut:
        """Remove a pasta (e as subcategorias dela) só se estiver vazia, contando os arquivados:
        todo relatório fica numa pasta, então os dela precisam ser movidos antes."""
        category = await self.get(category_id)
        children = [] if category.parent_id else await self._siblings(category.id)
        inside = await self.removal(category_id)
        if inside.reports or inside.archived:
            archived = f" ({inside.archived} arquivado{'s' if inside.archived > 1 else ''})"
            total = inside.reports + inside.archived
            raise FolderNotEmptyError(
                f"“{category.name}” tem {total} relatório{'s' if total > 1 else ''}"
                f"{archived if inside.archived else ''}. Mova para outra pasta antes de remover."
            )
        await self.session.delete(category)  # as subcategorias saem junto (ON DELETE CASCADE)
        await self.session.flush()
        await self._audit(
            "report_category.removed", category, {"subcategories_removed": len(children)}
        )
        await self.session.commit()
        return await self.overview()

    async def removal(self, category_id: uuid.UUID) -> RemovalOut:
        """Quantos relatórios (em uso e arquivados) há na pasta e nas subcategorias dela."""
        category = await self.get(category_id)
        children = [] if category.parent_id else await self._siblings(category.id)
        rows = await self.session.execute(
            select(Report.archived_at.is_not(None), func.count())
            .where(
                Report.organization_id == self.organization_id,
                Report.category_id.in_([category.id, *(c.id for c in children)]),
            )
            .group_by(Report.archived_at.is_not(None))
        )
        counts = {archived: count for archived, count in rows}
        return RemovalOut(reports=counts.get(False, 0), archived=counts.get(True, 0))

    # --- Internos -----------------------------------------------------------------------------

    async def _all(self) -> list[ReportCategory]:
        return list(
            await self.session.scalars(
                select(ReportCategory)
                .where(ReportCategory.organization_id == self.organization_id)
                .order_by(ReportCategory.position, ReportCategory.name_key)
            )
        )

    async def _siblings(self, parent_id: uuid.UUID | None) -> list[ReportCategory]:
        return [c for c in await self._all() if c.parent_id == parent_id]

    async def _ensure_free(self, name: str, parent: ReportCategory | None) -> None:
        siblings = await self._siblings(parent.id if parent else None)
        if any(c.name_key == label_key(name) for c in siblings):
            if parent:
                raise DuplicateCategoryError(
                    f"Já existe a subcategoria “{name}” em “{parent.name}”."
                )
            raise DuplicateCategoryError(f"Já existe a categoria “{name}”.")

    async def _flush(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as exc:  # duas pessoas criando o mesmo nome ao mesmo tempo
            await self.session.rollback()
            raise DuplicateCategoryError("Já existe uma categoria com este nome.") from exc

    async def _audit(self, action: str, category: ReportCategory, details: dict[str, Any]) -> None:
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="report_category",
            resource_id=str(category.id),
            client=self.client,
            details={"name": category.name, **details},
        )
