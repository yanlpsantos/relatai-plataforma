import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import Client, DbSession, Limiter, Principal, SettingsDep, require_permission
from app.connectors.base import ConnectionTestResult
from app.connectors.registry import CONNECTORS, connector_label
from app.core.rate_limit import DATASOURCE_TEST_PER_USER
from app.datasources.models import DataSource
from app.datasources.schemas import (
    ConnectionOptions,
    ConnectionTestOut,
    ConnectionTestRequest,
    ConnectorKindOut,
    DataSourceCreate,
    DataSourceOut,
    DataSourceUpdate,
)
from app.datasources.service import DataSourceService
from app.permissions.catalog import Permission

router = APIRouter(prefix="/datasources", tags=["datasources"])

Reader = Annotated[Principal, Depends(require_permission(Permission.DATASOURCE_READ))]
Manager = Annotated[Principal, Depends(require_permission(Permission.DATASOURCE_MANAGE))]


def _out(data_source: DataSource) -> DataSourceOut:
    return DataSourceOut(
        id=data_source.id,
        name=data_source.name,
        kind=data_source.kind,
        kind_label=connector_label(data_source.kind),
        host=data_source.host,
        port=data_source.port,
        database=data_source.database,
        username=data_source.username,
        options=ConnectionOptions(**data_source.options),
        status=data_source.status,
        last_tested_at=data_source.last_tested_at,
        last_test_message=data_source.last_test_message,
        last_test_category=data_source.last_test_category,
        server_version=data_source.server_version,
        read_only=data_source.read_only,
        discovered_at=data_source.discovered_at,
        discovered_table_count=data_source.discovered_table_count,
        created_at=data_source.created_at,
        updated_at=data_source.updated_at,
    )


def _test_out(result: ConnectionTestResult) -> ConnectionTestOut:
    return ConnectionTestOut(
        ok=result.ok,
        message=result.message,
        category=result.category.value if result.category else None,
        detail=result.detail,
        latency_ms=result.latency_ms,
        server_version=result.server_version,
        read_only=result.read_only,
    )


class DataSourceWithTest(DataSourceOut):
    test: ConnectionTestOut | None = None


def _service(
    principal: Principal, session: DbSession, settings: SettingsDep, client: Client
) -> DataSourceService:
    return DataSourceService(session, settings, principal.user, client)


@router.get("/kinds", response_model=list[ConnectorKindOut])
async def list_kinds(_: Reader) -> list[ConnectorKindOut]:
    return [
        ConnectorKindOut(
            kind=connector.kind,
            label=connector.label,
            default_port=connector.default_port,
            ssl_modes=list(connector.ssl_modes),
        )
        for connector in CONNECTORS
    ]


@router.get("", response_model=list[DataSourceOut])
async def list_data_sources(
    principal: Reader, session: DbSession, settings: SettingsDep, client: Client
) -> list[DataSourceOut]:
    return [_out(ds) for ds in await _service(principal, session, settings, client).list()]


@router.post("", response_model=DataSourceWithTest, status_code=status.HTTP_201_CREATED)
async def create_data_source(
    body: DataSourceCreate,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> DataSourceWithTest:
    await limiter.hit(DATASOURCE_TEST_PER_USER, str(principal.user.id))
    data_source, result = await _service(principal, session, settings, client).create(body)
    return DataSourceWithTest(**_out(data_source).model_dump(), test=_test_out(result))


@router.post("/test", response_model=ConnectionTestOut)
async def test_draft_connection(
    body: ConnectionTestRequest,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> ConnectionTestOut:
    await limiter.hit(DATASOURCE_TEST_PER_USER, str(principal.user.id))
    result = await _service(principal, session, settings, client).test_draft(body)
    return _test_out(result)


@router.get("/{data_source_id}", response_model=DataSourceOut)
async def get_data_source(
    data_source_id: uuid.UUID,
    principal: Reader,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> DataSourceOut:
    service = _service(principal, session, settings, client)
    return _out(await service.get(data_source_id))


@router.put("/{data_source_id}", response_model=DataSourceWithTest)
async def update_data_source(
    data_source_id: uuid.UUID,
    body: DataSourceUpdate,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> DataSourceWithTest:
    await limiter.hit(DATASOURCE_TEST_PER_USER, str(principal.user.id))
    service = _service(principal, session, settings, client)
    data_source, result = await service.update(data_source_id, body)
    return DataSourceWithTest(
        **_out(data_source).model_dump(), test=_test_out(result) if result else None
    )


@router.delete("/{data_source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_source(
    data_source_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> None:
    await _service(principal, session, settings, client).delete(data_source_id)


@router.post("/{data_source_id}/test", response_model=DataSourceWithTest)
async def test_saved_connection(
    data_source_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> DataSourceWithTest:
    await limiter.hit(DATASOURCE_TEST_PER_USER, str(principal.user.id))
    service = _service(principal, session, settings, client)
    data_source, result = await service.test_saved(data_source_id)
    return DataSourceWithTest(**_out(data_source).model_dump(), test=_test_out(result))
