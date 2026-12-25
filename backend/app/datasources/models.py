import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class DataSourceStatus(StrEnum):
    UNTESTED = "untested"
    OK = "ok"
    ERROR = "error"


class DataSource(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    """Conexão com um banco de dados do cliente. A senha é guardada cifrada (AES-256-GCM)."""

    __tablename__ = "data_sources"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))
    host: Mapped[str] = mapped_column(String(253))
    port: Mapped[int]
    database: Mapped[str] = mapped_column(String(128))
    username: Mapped[str] = mapped_column(String(128))
    password_encrypted: Mapped[str] = mapped_column(Text)
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")

    status: Mapped[str] = mapped_column(String(16), default=DataSourceStatus.UNTESTED.value)
    last_tested_at: Mapped[datetime | None]
    last_test_category: Mapped[str | None] = mapped_column(String(32))
    last_test_message: Mapped[str | None] = mapped_column(String(300))
    server_version: Mapped[str | None] = mapped_column(String(120))
    read_only: Mapped[bool | None]
    # Última descoberta bem-sucedida da estrutura (tabelas e colunas no catálogo).
    discovered_at: Mapped[datetime | None]
    discovered_table_count: Mapped[int | None]

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
