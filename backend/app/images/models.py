"""Biblioteca de imagens da organização (logos e figuras dos relatórios).

As imagens ficam no banco interno (junto do backup). Só PNG e JPEG, até 2 MB, conferidos pelo
conteúdo. “Remover da biblioteca” arquiva: relatórios que já usam a imagem continuam mostrando.
"""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, LargeBinary, String, func, text
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

NAME_MAX = 120


class OrganizationImage(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    __tablename__ = "images"
    __table_args__ = (
        # A mesma imagem enviada de novo é reaproveitada (por conteúdo, entre as ativas).
        Index(
            "uq_images_active_sha256",
            "organization_id",
            "sha256",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX))
    content_type: Mapped[str] = mapped_column(String(32))
    size: Mapped[int]
    width: Mapped[int]
    height: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    # Só carregado quando a imagem é servida (listar não traz os bytes).
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    archived_at: Mapped[datetime | None]


class DatabaseLogo(UUIDPrimaryKeyMixin, OrganizationScopedMixin, Base):
    """A logo de uma empresa, trazida do banco de dados do cliente (ver `database_logo.py`):
    uma cópia em PNG na biblioteca de imagens, por banco de dados e por empresa."""

    __tablename__ = "database_logos"
    __table_args__ = (Index("uq_database_logos_key", "data_source_id", "key_value", unique=True),)

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE")
    )
    origin: Mapped[str] = mapped_column(String(400))
    # O valor do campo da empresa (ex.: "1"); "" quando a tabela não diz a empresa.
    key_value: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(NAME_MAX))
    image_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("images.id", ondelete="RESTRICT"))
    refreshed_at: Mapped[datetime] = mapped_column(server_default=func.now())
