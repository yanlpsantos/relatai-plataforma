import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import anyio
from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.connectors.base import (
    ConnectionParams,
    ConnectionTestResult,
    ConnectorKind,
    DatabaseConnector,
)
from app.connectors.network import NetworkPolicy
from app.connectors.registry import connector_class
from app.core.config import Settings
from app.core.crypto import CryptoConfigError, SecretBox
from app.core.errors import AppError, ConflictError, NotFoundError
from app.datasources.models import DataSource, DataSourceStatus
from app.datasources.schemas import (
    ConnectionFields,
    ConnectionTestRequest,
    DataSourceCreate,
    DataSourceUpdate,
)
from app.db.base import ALPHABETICAL
from app.users.models import User

_CONNECTION_FIELDS = ("kind", "host", "port", "database", "username")
# O que muda o banco em si (não o acesso a ele).
_TARGET_FIELDS = ("kind", "host", "port", "database")
_thread_limiter: anyio.CapacityLimiter | None = None


def _limiter() -> anyio.CapacityLimiter:
    # Conectores usam drivers síncronos: rodam em threads, com teto de concorrência próprio.
    global _thread_limiter
    if _thread_limiter is None:
        _thread_limiter = anyio.CapacityLimiter(8)
    return _thread_limiter


async def run_connector[T](func: Callable[..., T], *args: Any) -> T:
    """Roda uma operação síncrona de conector numa thread, com o teto de concorrência deles."""
    return await anyio.to_thread.run_sync(func, *args, limiter=_limiter())


class PasswordRequiredError(AppError):
    code = "password_required"
    message = "Informe a senha do banco de dados."


class EncryptionNotConfiguredError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "encryption_not_configured"
    message = "O servidor não está configurado para guardar senhas com segurança."


def _secret_context(organization_id: uuid.UUID, data_source_id: uuid.UUID) -> str:
    return f"datasource:{organization_id}:{data_source_id}"


class DataSourceService:
    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.settings = settings
        self.user = user
        self.organization_id = user.organization_id
        self.client = client

    # --- Consultas --------------------------------------------------------------------------

    async def list(self) -> list[DataSource]:
        rows = await self.session.scalars(
            select(DataSource)
            .where(DataSource.organization_id == self.organization_id)
            .order_by(DataSource.name.collate(ALPHABETICAL))
        )
        return list(rows)

    async def get(self, data_source_id: uuid.UUID) -> DataSource:
        data_source = await self.session.scalar(
            select(DataSource).where(
                DataSource.id == data_source_id,
                DataSource.organization_id == self.organization_id,
            )
        )
        if data_source is None:
            raise NotFoundError("Fonte de dados não encontrada.")
        return data_source

    # --- Escrita ----------------------------------------------------------------------------

    async def create(self, data: DataSourceCreate) -> tuple[DataSource, ConnectionTestResult]:
        await self._ensure_unique_name(data.name)
        data_source = DataSource(
            id=uuid.uuid4(),
            organization_id=self.organization_id,
            name=data.name,
            created_by=self.user.id,
            **self._connection_values(data),
        )
        data_source.password_encrypted = self._encrypt(data_source, data.password)
        self.session.add(data_source)
        await self.session.flush()

        result = await self._test(data.kind, self._params(data, data.password))
        self._apply(data_source, result)
        await self._audit("datasource.created", data_source, result)
        await self.session.commit()
        return data_source, result

    async def update(
        self, data_source_id: uuid.UUID, data: DataSourceUpdate
    ) -> tuple[DataSource, ConnectionTestResult | None]:
        data_source = await self.get(data_source_id)
        if data.name != data_source.name:
            await self._ensure_unique_name(data.name)

        values = self._connection_values(data)
        changed = any(getattr(data_source, key) != values[key] for key in values)
        # Outro banco: as tabelas descobertas são do anterior. A descoberta fica pendente (as
        # telas pedem para descobrir de novo); o catálogo só muda quando ela rodar.
        if any(getattr(data_source, key) != values[key] for key in _TARGET_FIELDS):
            data_source.discovered_at = None
            data_source.discovered_table_count = None
        data_source.name = data.name
        for key, value in values.items():
            setattr(data_source, key, value)
        if data.password:
            data_source.password_encrypted = self._encrypt(data_source, data.password)
            changed = True

        result = None
        if changed:  # só testa de novo quando algo da conexão mudou
            result = await self._test(data.kind, self._params(data, self._decrypt(data_source)))
            self._apply(data_source, result)
        await self._audit("datasource.updated", data_source, result)
        await self.session.commit()
        return data_source, result

    async def delete(self, data_source_id: uuid.UUID) -> None:
        data_source = await self.get(data_source_id)
        await self._audit("datasource.deleted", data_source, None)
        await self.session.delete(data_source)
        await self.session.commit()

    # --- Testes de conexão ------------------------------------------------------------------

    async def test_saved(
        self, data_source_id: uuid.UUID
    ) -> tuple[DataSource, ConnectionTestResult]:
        data_source = await self.get(data_source_id)
        kind = ConnectorKind(data_source.kind)
        params = ConnectionParams(
            host=data_source.host,
            port=data_source.port,
            database=data_source.database,
            username=data_source.username,
            password=self._decrypt(data_source),
            options=data_source.options,
        )
        result = await self._test(kind, params)
        self._apply(data_source, result)
        await self._audit("datasource.tested", data_source, result)
        await self.session.commit()
        return data_source, result

    def connector_for(self, data_source: DataSource, *, query_timeout: int) -> DatabaseConnector:
        """Conector da fonte salva, com a senha decifrada só para esta operação."""
        params = ConnectionParams(
            host=data_source.host,
            port=data_source.port,
            database=data_source.database,
            username=data_source.username,
            password=self._decrypt(data_source),
            options=data_source.options,
        )
        return connector_class(ConnectorKind(data_source.kind))(
            params,
            network=NetworkPolicy.from_settings(self.settings),
            connect_timeout=self.settings.datasource_connect_timeout_seconds,
            query_timeout=query_timeout,
        )

    async def test_draft(self, data: ConnectionTestRequest) -> ConnectionTestResult:
        """Testa dados ainda não salvos (formulário). Não altera nenhuma fonte."""
        password = data.password
        if not password and data.data_source_id:
            password = self._decrypt(await self.get(data.data_source_id))
        if not password:
            raise PasswordRequiredError()
        result = await self._test(data.kind, self._params(data, password))
        await record_event(
            self.session,
            action="datasource.tested",
            outcome=AuditOutcome.SUCCESS if result.ok else AuditOutcome.FAILURE,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="data_source",
            resource_id=str(data.data_source_id) if data.data_source_id else None,
            client=self.client,
            details={
                "draft": True,
                "kind": data.kind.value,
                "host": data.host,
                "result": "ok" if result.ok else str(result.category),
            },
        )
        await self.session.commit()
        return result

    # --- Auxiliares -------------------------------------------------------------------------

    async def _ensure_unique_name(self, name: str) -> None:
        exists = await self.session.scalar(
            select(DataSource.id).where(
                DataSource.organization_id == self.organization_id, DataSource.name == name
            )
        )
        if exists:
            raise ConflictError("Já existe uma conexão com este nome.", code="name_taken")

    @staticmethod
    def _connection_values(data: ConnectionFields) -> dict[str, Any]:
        return {
            "kind": data.kind.value,
            "host": data.host,
            "port": data.port,
            "database": data.database,
            "username": data.username,
            "options": data.options.model_dump(exclude_none=True),
        }

    @staticmethod
    def _params(data: ConnectionFields, password: str) -> ConnectionParams:
        return ConnectionParams(
            host=data.host,
            port=data.port,
            database=data.database,
            username=data.username,
            password=password,
            options=data.options.model_dump(exclude_none=True),
        )

    def _box(self) -> SecretBox:
        try:
            return SecretBox.from_settings(self.settings)
        except CryptoConfigError as exc:
            raise EncryptionNotConfiguredError() from exc

    def _encrypt(self, data_source: DataSource, password: str) -> str:
        context = _secret_context(data_source.organization_id, data_source.id)
        return self._box().encrypt(password, context=context)

    def _decrypt(self, data_source: DataSource) -> str:
        context = _secret_context(data_source.organization_id, data_source.id)
        return self._box().decrypt(data_source.password_encrypted, context=context)

    async def _test(self, kind: ConnectorKind, params: ConnectionParams) -> ConnectionTestResult:
        connector = connector_class(kind)(
            params,
            network=NetworkPolicy.from_settings(self.settings),
            connect_timeout=self.settings.datasource_connect_timeout_seconds,
        )
        return await run_connector(connector.test_connection)

    @staticmethod
    def _apply(data_source: DataSource, result: ConnectionTestResult) -> None:
        data_source.status = (DataSourceStatus.OK if result.ok else DataSourceStatus.ERROR).value
        data_source.last_tested_at = datetime.now(UTC)
        data_source.last_test_category = result.category.value if result.category else None
        data_source.last_test_message = None if result.ok else result.message
        if result.ok:
            data_source.server_version = result.server_version
            data_source.read_only = result.read_only

    async def _audit(
        self, action: str, data_source: DataSource, result: ConnectionTestResult | None
    ) -> None:
        details: dict[str, Any] = {
            "name": data_source.name,
            "kind": data_source.kind,
            "host": data_source.host,
            "database": data_source.database,
        }
        if result is not None:
            details["result"] = "ok" if result.ok else str(result.category)
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="data_source",
            resource_id=str(data_source.id),
            client=self.client,
            details=details,
        )
