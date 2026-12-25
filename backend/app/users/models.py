import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, OrganizationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.organizations.models import Organization


class User(UUIDPrimaryKeyMixin, OrganizationScopedMixin, TimestampMixin, Base):
    __tablename__ = "users"

    # Sempre armazenado normalizado (minúsculas, sem espaços) — ver `normalize_email`.
    email: Mapped[str] = mapped_column(String(320), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    email_verified_at: Mapped[datetime | None]

    failed_login_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    # Vai no access token (claim `sv`). Incrementar invalida na hora os tokens já emitidos (troca
    # de senha, "sair de todos os dispositivos"); sem isso um JWT roubado valeria até expirar.
    session_version: Mapped[int] = mapped_column(default=0, server_default="0")
    # Convidado por um administrador. Enquanto `email_verified_at` for nulo, o convite
    # não foi aceito: a conta não tem senha utilizável.
    invited_at: Mapped[datetime | None]
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    organization: Mapped[Organization] = relationship(lazy="raise")


def normalize_email(email: str) -> str:
    return email.strip().lower()
