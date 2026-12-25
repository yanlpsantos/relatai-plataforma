"""Rotas da biblioteca de imagens.

Enviar e listar exigem `report:create` (quem monta relatórios); ver a imagem, `report:run` (quem
roda um relatório com logo precisa vê-lo); remover da biblioteca, `report:edit`. A logo da empresa:
ver, `report:run`; escolher ou retirar, `organization:manage`.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Client, DbSession, Limiter, Principal, require_permission
from app.core.errors import AppError
from app.core.rate_limit import IMAGE_UPLOAD_PER_USER
from app.images.content import MAX_BYTES
from app.images.service import ImageOut, ImageService, InvalidImageError
from app.permissions.catalog import Permission

router = APIRouter(prefix="/images", tags=["images"])

Creator = Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))]
Reader = Annotated[Principal, Depends(require_permission(Permission.REPORT_RUN))]
Editor = Annotated[Principal, Depends(require_permission(Permission.REPORT_EDIT))]
Manager = Annotated[Principal, Depends(require_permission(Permission.ORGANIZATION_MANAGE))]


class ImageTooLargeError(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "image_too_large"
    message = "A imagem pode ter no máximo 2 MB."


def _service(principal: Principal, session: DbSession, client: Client) -> ImageService:
    return ImageService(session, principal.user, client)


async def _read_limited(request: Request) -> bytes:
    """Corpo até 2 MB, lido em pedaços (para de ler assim que passa do limite)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise ImageTooLargeError
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BYTES:
            raise ImageTooLargeError
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
async def upload_image(
    request: Request,
    principal: Creator,
    session: DbSession,
    client: Client,
    limiter: Limiter,
    name: Annotated[str | None, Query(max_length=255)] = None,
) -> ImageOut:
    """O arquivo vai no corpo, cru (`Content-Type: image/png` ou `image/jpeg`), até 2 MB.

    O conteúdo é conferido (assinatura e cabeçalho); a mesma imagem enviada de novo é reaproveitada.
    """
    await limiter.hit(IMAGE_UPLOAD_PER_USER, str(principal.user.id))
    content_type = request.headers.get("content-type")
    if not content_type or content_type.split(";")[0].strip() not in {"image/png", "image/jpeg"}:
        raise InvalidImageError("Envie uma imagem PNG ou JPEG.")
    data = await _read_limited(request)
    return await _service(principal, session, client).upload(name, content_type, data)


@router.get("", response_model=list[ImageOut])
async def list_images(principal: Creator, session: DbSession, client: Client) -> list[ImageOut]:
    return await _service(principal, session, client).list_images()


@router.get("/{image_id}/content", response_class=Response)
async def image_content(
    image_id: uuid.UUID, principal: Reader, session: DbSession, client: Client
) -> Response:
    content_type, data = await _service(principal, session, client).content(image_id)
    return Response(
        content=data,
        media_type=content_type,
        headers={
            # O conteúdo de um id nunca muda.
            "Cache-Control": "private, max-age=86400, immutable",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_image(
    image_id: uuid.UUID, principal: Editor, session: DbSession, client: Client
) -> None:
    """Sai da biblioteca; relatórios que já usam a imagem continuam mostrando."""
    await _service(principal, session, client).archive(image_id)
