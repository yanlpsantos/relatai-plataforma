import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.models import (
    CatalogColumn,
    CatalogDiscovery,
    CatalogForeignKey,
    CatalogTable,
    CuratedMixin,
    DiscoveryStatus,
    names_from_comment,
)
from app.catalog.naming import DuplicateLabelError, full_name, label_key, shown_name
from app.catalog.relationships import links_for_table, sync_declared
from app.catalog.schemas import (
    CatalogOut,
    ChangesOut,
    ColumnChange,
    ColumnOut,
    CuratedUpdate,
    DiscoveryOut,
    DiscoveryRequest,
    SchemaOut,
    TableDetailOut,
    TableSummaryOut,
    TableUpdate,
)
from app.connectors import discovery
from app.connectors.discovery import DiscoveredTable, TooManyObjectsError
from app.connectors.session import ConnectorError
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.datasources.models import DataSource
from app.datasources.service import DataSourceService, run_connector
from app.users.models import User

# Um ERP grande tem milhares de tabelas num só schema.
MAX_OBJECTS = 10_000
# Ler a estrutura de um ERP grande leva mais que um teste de conexão.
QUERY_TIMEOUT_SECONDS = 60
MAX_LISTED_CHANGES = 200


class SourceUnavailableError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "source_unavailable"


def _apply_names_from_comment(item: CatalogTable | CatalogColumn, taken: set[str]) -> None:
    """Nome e descrição vindos do banco, enquanto ninguém os editou.

    Se o nome sugerido já é o de outro item (ERPs repetem comentários), vira só descrição.
    """
    if item.edited_at is not None:
        return
    label, description = names_from_comment(item.comment)
    if label and label_key(label) in taken:
        label, description = None, item.comment
    item.label, item.description = label, description
    taken.add(label_key(shown_name(item)))


class _Changes:
    def __init__(self) -> None:
        self.added_tables: list[str] = []
        self.removed_tables: list[str] = []
        self.added_columns: list[str] = []
        self.removed_columns: list[str] = []
        self.changed_columns: list[ColumnChange] = []

    def as_dict(self) -> dict[str, Any]:
        lists: dict[str, list[Any]] = {
            "added_tables": self.added_tables,
            "removed_tables": self.removed_tables,
            "added_columns": self.added_columns,
            "removed_columns": self.removed_columns,
            "changed_columns": self.changed_columns,
        }
        truncated = any(len(items) > MAX_LISTED_CHANGES for items in lists.values())
        return ChangesOut(
            **{key: items[:MAX_LISTED_CHANGES] for key, items in lists.items()},
            truncated=truncated,
        ).model_dump()


class CatalogService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.settings = settings
        self.user = user
        self.organization_id = user.organization_id
        self.client = client
        self.sources = DataSourceService(session, settings, user, client)

    # --- Descoberta --------------------------------------------------------------------------

    async def list_schemas(self, data_source_id: uuid.UUID) -> list[SchemaOut]:
        data_source = await self.sources.get(data_source_id)
        connector = self.sources.connector_for(data_source, query_timeout=QUERY_TIMEOUT_SECONDS)
        try:
            summaries = await run_connector(discovery.list_schemas, connector)
        except ConnectorError as exc:
            raise SourceUnavailableError(
                exc.message, details={"category": exc.category.value, "detail": exc.detail}
            ) from exc
        return [SchemaOut(name=s.name, tables=s.tables, views=s.views) for s in summaries]

    async def discover(self, data_source_id: uuid.UUID, request: DiscoveryRequest) -> DiscoveryOut:
        data_source = await self.sources.get(data_source_id)
        connector = self.sources.connector_for(data_source, query_timeout=QUERY_TIMEOUT_SECONDS)
        record = CatalogDiscovery(
            id=uuid.uuid4(),
            organization_id=self.organization_id,
            data_source_id=data_source.id,
            started_by=self.user.id,
            schemas=request.schemas,
            include_views=request.include_views,
        )
        started = time.perf_counter()
        try:
            found = await run_connector(
                lambda: discovery.discover(
                    connector,
                    request.schemas,
                    include_views=request.include_views,
                    max_objects=MAX_OBJECTS,
                )
            )
        except ConnectorError as exc:
            self._fail(record, exc.category.value, exc.message, exc.detail)
        except TooManyObjectsError as exc:
            self._fail(
                record,
                "too_many_objects",
                f"Encontramos {exc.found} tabelas e visões; o limite por descoberta é "
                f"{exc.limit}. Escolha menos áreas ou deixe as visões de fora.",
            )
        else:
            record.status = DiscoveryStatus.OK.value
            record.table_count = sum(1 for t in found if t.kind == "table")
            record.view_count = sum(1 for t in found if t.kind == "view")
            record.column_count = sum(len(t.columns) for t in found)
            record.changes = await self._merge(data_source, request, found)
            data_source.discovered_at = datetime.now(UTC)
            data_source.discovered_table_count = len(found)
        record.duration_ms = int((time.perf_counter() - started) * 1000)
        self.session.add(record)
        await self._audit(data_source, record)
        await self.session.commit()
        return self._discovery_out(record)

    @staticmethod
    def _fail(
        record: CatalogDiscovery, category: str, message: str, detail: str | None = None
    ) -> None:
        record.status = DiscoveryStatus.ERROR.value
        record.error_category = category
        record.error_message = message[:300]
        record.error_detail = detail[:300] if detail else None

    async def _merge(
        self, data_source: DataSource, request: DiscoveryRequest, found: list[DiscoveredTable]
    ) -> dict[str, Any] | None:
        """Grava o que foi encontrado e devolve as diferenças (None na primeira descoberta)."""
        now = datetime.now(UTC)
        existing = {
            (row.schema_name, row.name): row
            for row in await self.session.scalars(
                select(CatalogTable).where(CatalogTable.data_source_id == data_source.id)
            )
        }
        first = not existing
        changes = _Changes()

        # Fora do escopo desta descoberta (áreas não escolhidas, visões desmarcadas): sai do
        # catálogo. Não é "sumiu do banco", então não entra nas diferenças.
        in_scope = set(request.schemas)
        for key, row in list(existing.items()):
            if row.schema_name not in in_scope or (
                row.kind == "view" and not request.include_views
            ):
                await self.session.delete(row)
                del existing[key]

        columns_by_table: dict[uuid.UUID, dict[str, CatalogColumn]] = defaultdict(dict)
        if existing:
            table_ids = [row.id for row in existing.values()]
            for column in await self.session.scalars(
                select(CatalogColumn).where(CatalogColumn.table_id.in_(table_ids))
            ):
                columns_by_table[column.table_id][column.name] = column
            await self.session.execute(
                delete(CatalogForeignKey).where(CatalogForeignKey.table_id.in_(table_ids))
            )

        # 1º as tabelas (gravadas antes: colunas e ligações apontam para elas)…
        rows: list[tuple[DiscoveredTable, CatalogTable, bool]] = []
        for table in found:
            current = existing.get((table.schema, table.name))
            new_table = current is None or current.removed_at is not None
            row = current or CatalogTable(
                id=uuid.uuid4(),
                organization_id=self.organization_id,
                data_source_id=data_source.id,
                schema_name=table.schema,
                name=table.name,
                kind=table.kind,
            )
            if current is None:
                self.session.add(row)
            if new_table and not first:
                changes.added_tables.append(full_name(table.schema, table.name))
            row.kind = table.kind
            row.comment = table.comment
            row.removed_at = None
            rows.append((table, row, new_table))
        taken = {label_key(shown_name(row)) for _, row, _ in rows if row.edited_at}
        for _, row, _ in rows:
            _apply_names_from_comment(row, taken)
        await self.session.flush()

        # … depois colunas e ligações.
        for table, row, new_table in rows:
            self._merge_columns(row, table, columns_by_table[row.id], changes, now, new_table)
            for fk in table.foreign_keys:
                self.session.add(
                    CatalogForeignKey(
                        organization_id=self.organization_id,
                        table_id=row.id,
                        name=fk.name,
                        columns=list(fk.columns),
                        referred_schema=fk.referred_schema,
                        referred_table=fk.referred_table,
                        referred_columns=list(fk.referred_columns),
                    )
                )

        seen = {(table.schema, table.name) for table in found}
        for key, row in existing.items():
            if key not in seen and row.removed_at is None:
                row.removed_at = now
                changes.removed_tables.append(full_name(row.schema_name, row.name))
        await self.session.flush()
        await sync_declared(self.session, data_source.id, self.organization_id, now)
        return None if first else changes.as_dict()

    def _merge_columns(
        self,
        row: CatalogTable,
        table: DiscoveredTable,
        existing: dict[str, CatalogColumn],
        changes: _Changes,
        now: datetime,
        new_table: bool,
    ) -> None:
        names = set()
        merged: list[CatalogColumn] = []
        for column in table.columns:
            names.add(column.name)
            full = full_name(table.schema, table.name, column.name)
            current = existing.get(column.name)
            if current is None:
                current = CatalogColumn(
                    organization_id=self.organization_id,
                    table_id=row.id,
                    name=column.name,
                    # Arquivos e imagens não servem para relatório: começam desligados.
                    enabled=column.logical_type != "binary",
                )
                self.session.add(current)
                if not new_table:
                    changes.added_columns.append(full)
            elif current.removed_at is not None:
                changes.added_columns.append(full)
            elif current.data_type != column.data_type:
                changes.changed_columns.append(
                    ColumnChange(column=full, before=current.data_type, after=column.data_type)
                )
            current.position = column.position
            current.data_type = column.data_type
            current.logical_type = column.logical_type
            current.nullable = column.nullable
            current.primary_key = column.primary_key
            current.comment = column.comment
            current.removed_at = None
            merged.append(current)
        taken = {label_key(shown_name(c)) for c in merged if c.edited_at}
        for current in merged:
            _apply_names_from_comment(current, taken)
        for name, current in existing.items():
            if name not in names and current.removed_at is None:
                current.removed_at = now
                changes.removed_columns.append(full_name(table.schema, table.name, name))

    # --- Leitura ------------------------------------------------------------------------------

    async def catalog(self, data_source_id: uuid.UUID) -> CatalogOut:
        data_source = await self.sources.get(data_source_id)
        last = await self.session.scalar(
            select(CatalogDiscovery)
            .where(CatalogDiscovery.data_source_id == data_source.id)
            .order_by(CatalogDiscovery.created_at.desc())
            .limit(1)
        )
        column_count = (
            select(func.count())
            .where(CatalogColumn.table_id == CatalogTable.id, CatalogColumn.removed_at.is_(None))
            .scalar_subquery()
        )
        rows = await self.session.execute(
            select(CatalogTable, column_count)
            .where(CatalogTable.data_source_id == data_source.id)
            .order_by(
                CatalogTable.removed_at.is_not(None),
                func.lower(CatalogTable.schema_name),
                func.lower(CatalogTable.name),
            )
        )
        return CatalogOut(
            last_discovery=self._discovery_out(last) if last else None,
            tables=[self._table_out(table, count) for table, count in rows],
        )

    async def table(self, data_source_id: uuid.UUID, table_id: uuid.UUID) -> TableDetailOut:
        data_source = await self.sources.get(data_source_id)
        table = await self._get_table(data_source, table_id)

        columns = list(
            await self.session.scalars(
                select(CatalogColumn)
                .where(CatalogColumn.table_id == table.id)
                .order_by(CatalogColumn.removed_at.is_not(None), CatalogColumn.position)
            )
        )
        references, referenced_by, external = await links_for_table(
            self.session, data_source, table
        )
        present = sum(1 for c in columns if c.removed_at is None)
        return TableDetailOut(
            **self._table_out(table, present).model_dump(),
            columns=[
                ColumnOut(
                    **self._curated(c),
                    id=c.id,
                    name=c.name,
                    position=c.position,
                    data_type=c.data_type,
                    logical_type=c.logical_type,
                    nullable=c.nullable,
                    primary_key=c.primary_key,
                    comment=c.comment,
                    removed=c.removed_at is not None,
                )
                for c in columns
            ],
            references=references,
            referenced_by=referenced_by,
            external_references=external,
        )

    # --- Ajustes feitos por pessoas -----------------------------------------------------------

    async def update_table(
        self, data_source_id: uuid.UUID, table_id: uuid.UUID, update: TableUpdate
    ) -> TableDetailOut:
        """Nome amigável, descrição e "usar nos relatórios" da tabela e dos campos, de uma vez."""
        data_source = await self.sources.get(data_source_id)
        table = await self._get_table(data_source, table_id)
        now = datetime.now(UTC)

        table_changes = self._apply(table, update, now)
        if "label" in table_changes:
            other_tables = await self.session.scalars(
                select(CatalogTable).where(
                    CatalogTable.data_source_id == data_source.id,
                    CatalogTable.id != table.id,
                    CatalogTable.removed_at.is_(None),
                )
            )
            self._check_unique([table], list(other_tables), "Já existe outra tabela com o nome")

        columns = {
            column.id: column
            for column in await self.session.scalars(
                select(CatalogColumn).where(CatalogColumn.table_id == table.id)
            )
        }
        renamed: list[CatalogColumn] = []
        changed_columns: list[str] = []
        for item in update.columns:
            column = columns.get(item.id)
            if column is None:
                raise NotFoundError("Campo não encontrado nesta tabela.")
            fields = self._apply(column, item, now)
            if fields:
                changed_columns.append(column.name)
            if "label" in fields:
                renamed.append(column)
        if renamed:
            other_columns = [
                c for c in columns.values() if c not in renamed and c.removed_at is None
            ]
            self._check_unique(renamed, other_columns, "Já existe outro campo com o nome")

        if table_changes or changed_columns:
            await record_event(
                self.session,
                action="catalog.table_updated",
                outcome=AuditOutcome.SUCCESS,
                organization_id=self.organization_id,
                actor_user_id=self.user.id,
                resource_type="catalog_table",
                resource_id=str(table.id),
                client=self.client,
                details={
                    "data_source": data_source.name,
                    "table": full_name(table.schema_name, table.name),
                    "fields": sorted(table_changes),
                    "columns": changed_columns[:MAX_LISTED_CHANGES],
                    "column_count": len(changed_columns),
                },
            )
            await self.session.commit()
        return await self.table(data_source_id, table_id)

    @staticmethod
    def _apply(item: CuratedMixin, update: CuratedUpdate, now: datetime) -> set[str]:
        """Aplica só o que veio no pedido e devolve o que de fato mudou."""
        changed: set[str] = set()
        sent = update.model_fields_set
        for field in ("label", "description"):
            if field in sent and getattr(item, field) != getattr(update, field):
                setattr(item, field, getattr(update, field))
                changed.add(field)
        if changed:
            item.edited_at = now
            item.from_ai = False  # agora é da pessoa
        if "enabled" in sent and update.enabled is not None and item.enabled != update.enabled:
            item.enabled = update.enabled
            changed.add("enabled")
        return changed

    @staticmethod
    def _check_unique(
        renamed: list[CatalogTable] | list[CatalogColumn],
        others: list[CatalogTable] | list[CatalogColumn],
        message: str,
    ) -> None:
        """Dois itens com o mesmo nome confundiriam quem monta relatórios (e o Copilot)."""
        seen = {label_key(shown_name(item)): item for item in others}
        for item in renamed:
            key = label_key(shown_name(item))
            clash = seen.get(key)
            if clash is not None:
                raise DuplicateLabelError(
                    f"{message} “{shown_name(item)}”. Escolha outro.",
                    details={"ids": [str(item.id), str(clash.id)]},
                )
            seen[key] = item

    async def _get_table(self, data_source: DataSource, table_id: uuid.UUID) -> CatalogTable:
        table = await self.session.scalar(
            select(CatalogTable).where(
                CatalogTable.id == table_id, CatalogTable.data_source_id == data_source.id
            )
        )
        if table is None:
            raise NotFoundError("Tabela não encontrada no catálogo.")
        return table

    # --- Auxiliares ---------------------------------------------------------------------------

    @staticmethod
    def _table_out(table: CatalogTable, column_count: int) -> TableSummaryOut:
        return TableSummaryOut(
            **CatalogService._curated(table),
            id=table.id,
            schema_name=table.schema_name,
            name=table.name,
            kind=table.kind,
            comment=table.comment,
            column_count=column_count,
            removed=table.removed_at is not None,
        )

    @staticmethod
    def _curated(item: CuratedMixin) -> dict[str, Any]:
        return {
            "label": item.label,
            "description": item.description,
            "enabled": item.enabled,
            "edited": item.edited_at is not None and not item.from_ai,
            "from_ai": item.from_ai,
        }

    @staticmethod
    def _discovery_out(record: CatalogDiscovery) -> DiscoveryOut:
        return DiscoveryOut(
            id=record.id,
            created_at=record.created_at,
            status=record.status,
            schemas=record.schemas,
            include_views=record.include_views,
            table_count=record.table_count,
            view_count=record.view_count,
            column_count=record.column_count,
            duration_ms=record.duration_ms,
            error_category=record.error_category,
            error_message=record.error_message,
            error_detail=record.error_detail,
            changes=ChangesOut(**record.changes) if record.changes else None,
        )

    async def _audit(self, data_source: DataSource, record: CatalogDiscovery) -> None:
        await record_event(
            self.session,
            action="datasource.discovered",
            outcome=AuditOutcome.SUCCESS if record.status == "ok" else AuditOutcome.FAILURE,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="data_source",
            resource_id=str(data_source.id),
            client=self.client,
            details={
                "name": data_source.name,
                "schemas": record.schemas,
                "include_views": record.include_views,
                "result": record.status if record.status == "ok" else record.error_category,
                "tables": record.table_count,
                "views": record.view_count,
                "columns": record.column_count,
            },
        )
