from sqlalchemy import String, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Domínios para onde os relatórios agendados podem ir (ex.: "empresa.com.br"); vazio = qualquer.
    email_domains: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
