import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

# Nomes determinísticos de constraints → migrações Alembic estáveis entre bancos/ambientes.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    # Busca valores gerados pelo banco (created_at/updated_at) via RETURNING no próprio
    # INSERT/UPDATE: em sessões async não há carregamento preguiçoso depois do commit.
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class OrganizationScopedMixin:
    """Todo recurso de negócio pertence a exatamente uma organização (isolamento multi-tenant)."""

    @declared_attr
    def organization_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            ForeignKey("organizations.id", ondelete="RESTRICT"), index=True, nullable=False
        )


# Ordem alfabética brasileira no banco interno (PostgreSQL com ICU): “Álvaro” perto de “Alvo”,
# maiúsculas e minúsculas juntas. Uso: `.order_by(Model.name.collate(ALPHABETICAL))`.
ALPHABETICAL = "und-x-icu"
