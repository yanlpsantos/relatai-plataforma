import hashlib
import unicodedata
import uuid
from datetime import UTC, datetime

from fastapi import status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.core.errors import AppError, NotFoundError
from app.images.content import NotAnImageError, inspect
from app.images.models import NAME_MAX, OrganizationImage
from app.users.models import User


class InvalidImageError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_image"


class ImageOut(BaseModel):
    id: uuid.UUID
    name: str
    content_type: str
    size: int
    width: int
    height: int
    created_at: datetime


def clean_name(name: str | None) -> str:
    """Nome do arquivo para mostrar: sem caminho, sem caracteres de controle, uma linha."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    printable = "".join(c for c in base if unicodedata.category(c)[0] != "C")
    return " ".join(printable.split())[:NAME_MAX] or "imagem"


def _out(image: OrganizationImage) -> ImageOut:
    return ImageOut(
        id=image.id,
        name=image.name,
        content_type=image.content_type,
        size=image.size,
        width=image.width,
        height=image.height,
        created_at=image.created_at,
    )


class ImageService:
    def __init__(self, session: AsyncSession, user: User, client: ClientInfo) -> None:
        self.session = session
        self.user = user
        self.client = client

    async def upload(self, name: str | None, declared_type: str | None, data: bytes) -> ImageOut:
        try:
            info = inspect(data)
        except NotAnImageError as exc:
            raise InvalidImageError(str(exc)) from exc
        if declared_type and declared_type.split(";")[0].strip() != info.content_type:
            raise InvalidImageError("O tipo do arquivo não confere com o conteúdo.")
        digest = hashlib.sha256(data).hexdigest()
        existing = await self.session.scalar(
            select(OrganizationImage).where(
                OrganizationImage.organization_id == self.user.organization_id,
                OrganizationImage.sha256 == digest,
                OrganizationImage.archived_at.is_(None),
            )
        )
        if existing is not None:  # a mesma imagem de novo: reaproveita
            return _out(existing)
        image = OrganizationImage(
            organization_id=self.user.organization_id,
            name=clean_name(name),
            content_type=info.content_type,
            size=len(data),
            width=info.width,
            height=info.height,
            sha256=digest,
            data=data,
            created_by=self.user.id,
        )
        self.session.add(image)
        await self.session.flush()
        await self._audit("image.uploaded", image)
        await self.session.commit()
        return _out(image)

    async def list_images(self) -> list[ImageOut]:
        images = await self.session.scalars(
            select(OrganizationImage)
            .where(
                OrganizationImage.organization_id == self.user.organization_id,
                OrganizationImage.archived_at.is_(None),
            )
            .order_by(OrganizationImage.created_at.desc())
        )
        return [_out(image) for image in images]

    async def content(self, image_id: uuid.UUID) -> tuple[str, bytes]:
        """Bytes da imagem (inclusive arquivada: relatórios antigos continuam mostrando)."""
        image = await self._get(image_id, with_data=True)
        return image.content_type, image.data

    async def archive(self, image_id: uuid.UUID) -> None:
        image = await self._get(image_id)
        if image.archived_at is None:
            image.archived_at = datetime.now(UTC)
            await self._audit("image.removed", image)
            await self.session.commit()

    async def _get(self, image_id: uuid.UUID, *, with_data: bool = False) -> OrganizationImage:
        query = select(OrganizationImage).where(
            OrganizationImage.id == image_id,
            OrganizationImage.organization_id == self.user.organization_id,
        )
        if with_data:  # os bytes são carregados à parte (sessão assíncrona: nada preguiçoso)
            query = query.options(undefer(OrganizationImage.data))
        image = await self.session.scalar(query)
        if image is None:
            raise NotFoundError("Imagem não encontrada.")
        return image

    async def _audit(self, action: str, image: OrganizationImage) -> None:
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.user.organization_id,
            actor_user_id=self.user.id,
            resource_type="image",
            resource_id=str(image.id),
            client=self.client,
            details={
                "name": image.name,
                "content_type": image.content_type,
                "size": image.size,
                "width": image.width,
                "height": image.height,
            },
        )
