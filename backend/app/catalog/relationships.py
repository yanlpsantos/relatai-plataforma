"""Ligações entre tabelas do catálogo.

- As do banco (FKs) são sincronizadas a cada descoberta: novas entram ligadas, as que somem ficam
  marcadas (`removed_at`) e voltam se a FK voltar. A pessoa só liga/desliga e renomeia.
- As manuais cobrem bancos que não declaram FKs (comum em ERPs de RH), inclusive por mais de um
  par de campos.
- Nome automático: o nome amigável do campo, quando a ligação usa um campo só e ele tem nome
  (ex.: `manager_id` → "Gestor imediato"); senão o nome da tabela de destino. Se dois nomes
  automáticos da mesma tabela coincidirem, os campos entram entre parênteses.
"""

import uuid
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.models import (
    CatalogColumn,
    CatalogForeignKey,
    CatalogRelationship,
    CatalogTable,
    RelationshipOrigin,
)
from app.catalog.naming import DuplicateLabelError, full_name, label_key, shown_name
from app.catalog.schemas import (
    ExternalLinkOut,
    LinkColumnOut,
    PairOut,
    RelationshipCreate,
    RelationshipOut,
    RelationshipUpdate,
)
from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.datasources.models import DataSource
from app.datasources.service import DataSourceService
from app.users.models import User

# Tipos simples que podem ser comparados entre si numa ligação.
_FAMILIES = {
    "text": "text",
    "integer": "number",
    "decimal": "number",
    "date": "date",
    "datetime": "date",
    "time": "time",
    "boolean": "boolean",
    "binary": "binary",
}


class InvalidRelationshipError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_relationship"


def _key(
    from_table_id: uuid.UUID,
    to_table_id: uuid.UUID,
    from_columns: list[str],
    to_columns: list[str],
) -> tuple[uuid.UUID, uuid.UUID, frozenset[tuple[str, str]]]:
    return from_table_id, to_table_id, frozenset(zip(from_columns, to_columns, strict=True))


async def sync_declared(
    session: AsyncSession, data_source_id: uuid.UUID, organization_id: uuid.UUID, now: datetime
) -> None:
    """Deixa as ligações "do banco" iguais às FKs da última descoberta, sem perder os ajustes."""
    tables = {
        (row.schema_name, row.name): row
        for row in await session.scalars(
            select(CatalogTable).where(
                CatalogTable.data_source_id == data_source_id, CatalogTable.removed_at.is_(None)
            )
        )
    }
    live_ids = [row.id for row in tables.values()]
    existing = {
        _key(rel.from_table_id, rel.to_table_id, rel.from_columns, rel.to_columns): rel
        for rel in await session.scalars(
            select(CatalogRelationship).where(
                CatalogRelationship.data_source_id == data_source_id,
                CatalogRelationship.origin == RelationshipOrigin.DECLARED.value,
            )
        )
    }
    seen = set()
    for fk in await session.scalars(
        select(CatalogForeignKey).where(CatalogForeignKey.table_id.in_(live_ids))
    ):
        target = tables.get((fk.referred_schema, fk.referred_table))
        if target is None or len(fk.columns) != len(fk.referred_columns):
            continue
        key = _key(fk.table_id, target.id, fk.columns, fk.referred_columns)
        seen.add(key)
        current = existing.get(key)
        if current is None:
            current = CatalogRelationship(
                organization_id=organization_id,
                data_source_id=data_source_id,
                from_table_id=fk.table_id,
                to_table_id=target.id,
                from_columns=list(fk.columns),
                to_columns=list(fk.referred_columns),
                origin=RelationshipOrigin.DECLARED.value,
                enabled=True,
            )
            session.add(current)
            existing[key] = current
        current.removed_at = None
    for key, rel in existing.items():
        if key not in seen and rel.removed_at is None:
            rel.removed_at = now
    await session.flush()


class _Context:
    """Tabelas, campos e ligações de uma fonte, para descrever e validar ligações."""

    def __init__(self, session: AsyncSession, data_source: DataSource) -> None:
        self.session = session
        self.data_source = data_source
        self.tables: dict[uuid.UUID, CatalogTable] = {}
        self.columns: dict[uuid.UUID, dict[str, CatalogColumn]] = defaultdict(dict)
        self.outgoing: dict[uuid.UUID, list[CatalogRelationship]] = defaultdict(list)
        self.relationships: list[CatalogRelationship] = []

    @classmethod
    async def load(cls, session: AsyncSession, data_source: DataSource) -> "_Context":
        context = cls(session, data_source)
        context.tables = {
            row.id: row
            for row in await session.scalars(
                select(CatalogTable).where(CatalogTable.data_source_id == data_source.id)
            )
        }
        context.relationships = list(
            await session.scalars(
                select(CatalogRelationship)
                .where(CatalogRelationship.data_source_id == data_source.id)
                .order_by(CatalogRelationship.created_at)
            )
        )
        for rel in context.relationships:
            context.outgoing[rel.from_table_id].append(rel)
        return context

    async def load_columns(self, table_ids: set[uuid.UUID]) -> None:
        missing = [table_id for table_id in table_ids if table_id not in self.columns]
        if not missing:
            return
        for column in await self.session.scalars(
            select(CatalogColumn).where(CatalogColumn.table_id.in_(missing))
        ):
            self.columns[column.table_id][column.name] = column

    def live_table(self, table_id: uuid.UUID) -> CatalogTable:
        table = self.tables.get(table_id)
        if table is None or table.removed_at is not None:
            raise NotFoundError("Tabela não encontrada no catálogo.")
        return table

    def column(self, table_id: uuid.UUID, name: str) -> CatalogColumn | None:
        column = self.columns[table_id].get(name)
        return column if column is not None and column.removed_at is None else None

    # --- Nomes ---------------------------------------------------------------------------------

    def _auto_name(self, rel: CatalogRelationship) -> str:
        if len(rel.from_columns) == 1:
            column = self.column(rel.from_table_id, rel.from_columns[0])
            if column is not None and column.label:
                return column.label
        target = self.tables.get(rel.to_table_id)
        return shown_name(target) if target is not None else "?"

    def names(self, from_table_id: uuid.UUID) -> dict[uuid.UUID, str]:
        """Nome visível de cada ligação que sai de uma tabela."""
        rels = self.outgoing[from_table_id]
        base = {rel.id: rel.name or self._auto_name(rel) for rel in rels}
        repeated = Counter(
            label_key(base[rel.id]) for rel in rels if rel.name is None and rel.removed_at is None
        )
        names = {}
        for rel in rels:
            name = base[rel.id]
            if rel.name is None and repeated[label_key(name)] > 1:
                name = f"{name} ({', '.join(rel.from_columns)})"
            names[rel.id] = name
        return names

    def check_name(self, rel: CatalogRelationship) -> None:
        """Duas ligações da mesma tabela com o mesmo nome confundiriam quem monta relatórios."""
        names = self.names(rel.from_table_id)
        mine = label_key(names[rel.id])
        for other in self.outgoing[rel.from_table_id]:
            if (
                other.id != rel.id
                and other.removed_at is None
                and label_key(names[other.id]) == mine
            ):
                raise DuplicateLabelError(
                    f"Esta tabela já tem uma ligação chamada “{names[rel.id]}”. Dê outro nome.",
                    details={"ids": [str(rel.id), str(other.id)]},
                )

    # --- Saída ---------------------------------------------------------------------------------

    def _link_column(self, table_id: uuid.UUID, name: str) -> LinkColumnOut:
        column = self.column(table_id, name)
        return LinkColumnOut(name=name, label=column.label if column else None)

    def out(self, rel: CatalogRelationship) -> RelationshipOut:
        source = self.tables[rel.from_table_id]
        target = self.tables[rel.to_table_id]
        pairs = list(zip(rel.from_columns, rel.to_columns, strict=True))
        columns = [(self.column(source.id, a), self.column(target.id, b)) for a, b in pairs]
        broken = (
            source.removed_at is not None
            or target.removed_at is not None
            or any(a is None or b is None for a, b in columns)
        )
        families = [
            (_FAMILIES.get(a.logical_type), _FAMILIES.get(b.logical_type))
            for a, b in columns
            if a is not None and b is not None
        ]
        return RelationshipOut(
            id=rel.id,
            origin=rel.origin,
            name=self.names(rel.from_table_id)[rel.id],
            custom_name=rel.name,
            enabled=rel.enabled,
            removed=rel.removed_at is not None,
            broken=broken,
            type_mismatch=any(a and b and a != b for a, b in families),
            from_table_id=source.id,
            from_table=shown_name(source),
            from_table_name=source.name,
            to_table_id=target.id,
            to_table=shown_name(target),
            to_table_name=target.name,
            pairs=[
                PairOut(
                    from_column=self._link_column(source.id, a),
                    to_column=self._link_column(target.id, b),
                )
                for a, b in pairs
            ],
        )


async def links_for_table(
    session: AsyncSession, data_source: DataSource, table: CatalogTable
) -> tuple[list[RelationshipOut], list[RelationshipOut], list[ExternalLinkOut]]:
    """Ligações que saem da tabela, as que chegam nela e as FKs para fora do catálogo."""
    context = await _Context.load(session, data_source)
    outgoing = context.outgoing[table.id]
    incoming = [
        rel
        for rel in context.relationships
        if rel.to_table_id == table.id and context.tables[rel.from_table_id].removed_at is None
    ]
    await context.load_columns(
        {table.id} | {rel.to_table_id for rel in outgoing} | {rel.from_table_id for rel in incoming}
    )
    references = sorted((context.out(rel) for rel in outgoing), key=lambda r: r.name.lower())
    referenced_by = sorted(
        (context.out(rel) for rel in incoming), key=lambda r: (r.from_table.lower(), r.name.lower())
    )

    live = {
        (row.schema_name, row.name) for row in context.tables.values() if row.removed_at is None
    }
    external = [
        ExternalLinkOut(
            columns=fk.columns,
            other_schema=fk.referred_schema,
            other_table=fk.referred_table,
            other_columns=fk.referred_columns,
        )
        for fk in await session.scalars(
            select(CatalogForeignKey)
            .where(CatalogForeignKey.table_id == table.id)
            .order_by(CatalogForeignKey.referred_table)
        )
        if (fk.referred_schema, fk.referred_table) not in live
    ]
    return references, referenced_by, external


class RelationshipService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.user = user
        self.organization_id = user.organization_id
        self.client = client
        self.sources = DataSourceService(session, settings, user, client)

    async def create(self, data_source_id: uuid.UUID, body: RelationshipCreate) -> RelationshipOut:
        data_source = await self.sources.get(data_source_id)
        context = await _Context.load(self.session, data_source)
        source = context.live_table(body.from_table_id)
        target = context.live_table(body.to_table_id)
        await context.load_columns({source.id, target.id})

        from_columns = [pair.from_column for pair in body.pairs]
        to_columns = [pair.to_column for pair in body.pairs]
        if len(set(from_columns)) != len(from_columns):
            raise InvalidRelationshipError(
                "Cada campo desta tabela só pode aparecer uma vez na ligação."
            )
        for table, names in ((source, from_columns), (target, to_columns)):
            for name in names:
                if context.column(table.id, name) is None:
                    raise InvalidRelationshipError(
                        f"O campo {name} não existe em {shown_name(table)}."
                    )

        wanted = _key(source.id, target.id, from_columns, to_columns)
        for other in context.outgoing[source.id]:
            same = _key(
                other.from_table_id, other.to_table_id, other.from_columns, other.to_columns
            )
            if other.removed_at is None and same == wanted:
                raise ConflictError("Essa ligação já existe.", code="duplicate_relationship")

        rel = CatalogRelationship(
            id=uuid.uuid4(),
            organization_id=self.organization_id,
            data_source_id=data_source.id,
            from_table_id=source.id,
            to_table_id=target.id,
            from_columns=from_columns,
            to_columns=to_columns,
            origin=RelationshipOrigin.MANUAL.value,
            name=body.name,
            enabled=True,
            created_by=self.user.id,
        )
        context.outgoing[source.id].append(rel)
        context.check_name(rel)
        self.session.add(rel)
        await self.session.flush()
        await self._audit("catalog.relationship_created", data_source, context, rel)
        await self.session.commit()
        return context.out(rel)

    async def update(
        self, data_source_id: uuid.UUID, relationship_id: uuid.UUID, body: RelationshipUpdate
    ) -> RelationshipOut:
        data_source = await self.sources.get(data_source_id)
        context = await _Context.load(self.session, data_source)
        rel = self._find(context, relationship_id)
        await context.load_columns({rel.from_table_id, rel.to_table_id})

        changed = []
        sent = body.model_fields_set
        if "name" in sent and rel.name != body.name:
            rel.name = body.name
            context.check_name(rel)
            changed.append("name")
        if "enabled" in sent and body.enabled is not None and rel.enabled != body.enabled:
            rel.enabled = body.enabled
            changed.append("enabled")
        if changed:
            await self._audit(
                "catalog.relationship_updated", data_source, context, rel, fields=changed
            )
            await self.session.commit()
        return context.out(rel)

    async def delete(self, data_source_id: uuid.UUID, relationship_id: uuid.UUID) -> None:
        data_source = await self.sources.get(data_source_id)
        context = await _Context.load(self.session, data_source)
        rel = self._find(context, relationship_id)
        if rel.origin == RelationshipOrigin.DECLARED.value:
            raise ConflictError(
                "Ligações que vêm do banco não podem ser excluídas. "
                "Desligue-a se não quiser usá-la.",
                code="declared_relationship",
            )
        await self._audit("catalog.relationship_deleted", data_source, context, rel)
        await self.session.delete(rel)
        await self.session.commit()

    @staticmethod
    def _find(context: _Context, relationship_id: uuid.UUID) -> CatalogRelationship:
        for rel in context.relationships:
            if rel.id == relationship_id:
                return rel
        raise NotFoundError("Ligação não encontrada.")

    async def _audit(
        self,
        action: str,
        data_source: DataSource,
        context: _Context,
        rel: CatalogRelationship,
        fields: list[str] | None = None,
    ) -> None:
        source = context.tables[rel.from_table_id]
        target = context.tables[rel.to_table_id]
        details: dict[str, Any] = {
            "data_source": data_source.name,
            "origin": rel.origin,
            "from": full_name(source.schema_name, source.name),
            "to": full_name(target.schema_name, target.name),
            "pairs": [f"{a} = {b}" for a, b in zip(rel.from_columns, rel.to_columns, strict=True)],
        }
        if fields:
            details["fields"] = fields
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="catalog_relationship",
            resource_id=str(rel.id),
            client=self.client,
            details=details,
        )
