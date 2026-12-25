import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.api.deps import Client, DbSession, Limiter, Principal, SettingsDep, require_permission
from app.catalog.relationships import RelationshipService
from app.catalog.schemas import (
    CatalogOut,
    DiscoveryOut,
    DiscoveryRequest,
    RelationshipCreate,
    RelationshipOut,
    RelationshipUpdate,
    SchemaOut,
    TableDetailOut,
    TableUpdate,
)
from app.catalog.service import CatalogService
from app.catalog.study import (
    DecideIn,
    DecideOut,
    StudyOut,
    StudyService,
    StudyStateOut,
    TableSuggestionsOut,
)
from app.catalog.values import FieldValuesOut, FieldValuesService
from app.core.rate_limit import (
    CATALOG_VALUES_PER_USER,
    DATASOURCE_DISCOVERY_PER_USER,
    DATASOURCE_TEST_PER_USER,
)
from app.images.database_logo import DatabaseLogos, LogosOut, logos_out
from app.permissions.catalog import Permission

router = APIRouter(prefix="/datasources/{data_source_id}", tags=["catalog"])

Reader = Annotated[Principal, Depends(require_permission(Permission.DATASOURCE_READ))]
Manager = Annotated[Principal, Depends(require_permission(Permission.DATASOURCE_MANAGE))]
Creator = Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))]


def _service(
    principal: Principal, session: DbSession, settings: SettingsDep, client: Client
) -> CatalogService:
    return CatalogService(session, settings, principal.user, client)


@router.get("/schemas", response_model=list[SchemaOut])
async def list_schemas(
    data_source_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> list[SchemaOut]:
    """Áreas (schemas) do banco que o usuário da conexão consegue ver, com a contagem."""
    await limiter.hit(DATASOURCE_TEST_PER_USER, str(principal.user.id))
    return await _service(principal, session, settings, client).list_schemas(data_source_id)


@router.post("/discover", response_model=DiscoveryOut)
async def discover(
    data_source_id: uuid.UUID,
    body: DiscoveryRequest,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> DiscoveryOut:
    """Lê a estrutura do banco e atualiza o catálogo. Falhas voltam como `status: "error"`."""
    await limiter.hit(DATASOURCE_DISCOVERY_PER_USER, str(principal.user.id))
    service = _service(principal, session, settings, client)
    return await service.discover(data_source_id, body)


@router.get("/catalog", response_model=CatalogOut)
async def get_catalog(
    data_source_id: uuid.UUID,
    principal: Reader,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> CatalogOut:
    return await _service(principal, session, settings, client).catalog(data_source_id)


@router.get("/catalog/tables/{table_id}", response_model=TableDetailOut)
async def get_table(
    data_source_id: uuid.UUID,
    table_id: uuid.UUID,
    principal: Reader,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> TableDetailOut:
    service = _service(principal, session, settings, client)
    return await service.table(data_source_id, table_id)


@router.patch("/catalog/tables/{table_id}", response_model=TableDetailOut)
async def update_table(
    data_source_id: uuid.UUID,
    table_id: uuid.UUID,
    body: TableUpdate,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> TableDetailOut:
    """Nome amigável, descrição e "usar nos relatórios" da tabela e dos campos enviados."""
    service = _service(principal, session, settings, client)
    return await service.update_table(data_source_id, table_id, body)


def _relationships(
    principal: Principal, session: DbSession, settings: SettingsDep, client: Client
) -> RelationshipService:
    return RelationshipService(session, settings, principal.user, client)


@router.post(
    "/catalog/relationships", response_model=RelationshipOut, status_code=status.HTTP_201_CREATED
)
async def create_relationship(
    data_source_id: uuid.UUID,
    body: RelationshipCreate,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> RelationshipOut:
    """Ligação manual: cada linha de uma tabela aponta para uma de outra pelos campos pareados."""
    service = _relationships(principal, session, settings, client)
    return await service.create(data_source_id, body)


@router.patch("/catalog/relationships/{relationship_id}", response_model=RelationshipOut)
async def update_relationship(
    data_source_id: uuid.UUID,
    relationship_id: uuid.UUID,
    body: RelationshipUpdate,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> RelationshipOut:
    """Renomeia ou liga/desliga (vale para as do banco e as manuais)."""
    service = _relationships(principal, session, settings, client)
    return await service.update(data_source_id, relationship_id, body)


@router.delete("/catalog/relationships/{relationship_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_relationship(
    data_source_id: uuid.UUID,
    relationship_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> None:
    """Só as manuais; as do banco são desligadas, não excluídas."""
    service = _relationships(principal, session, settings, client)
    await service.delete(data_source_id, relationship_id)


@router.get("/catalog/columns/{column_id}/values", response_model=FieldValuesOut)
async def field_values(
    data_source_id: uuid.UUID,
    column_id: uuid.UUID,
    principal: Creator,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> FieldValuesOut:
    """Valores distintos de um campo (texto ou número inteiro), em ordem, até 500.

    Para escolher o valor de um filtro e as opções de uma pergunta no editor. Consulta o banco do
    cliente (somente leitura) e fica na auditoria, sem os valores.
    """
    await limiter.hit(CATALOG_VALUES_PER_USER, str(principal.user.id))
    service = FieldValuesService(session, settings, principal.user, client)
    return await service.values(data_source_id, column_id)


# --- Estudar o banco com a IA ------------------------------------------------------------------


class StudyIn(BaseModel):
    prefix: str | None = Field(default=None, max_length=64)


def _studies(
    principal: Principal, session: DbSession, settings: SettingsDep, client: Client
) -> StudyService:
    return StudyService(session, settings, principal.user, client)


@router.get("/catalog/study", response_model=StudyStateOut)
async def study_state(
    data_source_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    prefix: str | None = None,
) -> StudyStateOut:
    """O último estudo (andamento) e quantas tabelas seriam estudadas agora."""
    service = _studies(principal, session, settings, client)
    return await service.state(data_source_id, (prefix or "").strip()[:64] or None)


@router.post("/catalog/study", response_model=StudyOut, status_code=status.HTTP_202_ACCEPTED)
async def start_study(
    data_source_id: uuid.UUID,
    body: StudyIn,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> StudyOut:
    """Começa o estudo no robô: a IA lê só a estrutura das tabelas sem nome amigável."""
    prefix = (body.prefix or "").strip() or None
    return await _studies(principal, session, settings, client).start(data_source_id, prefix)


@router.get("/catalog/study/{study_id}/suggestions", response_model=list[TableSuggestionsOut])
async def study_suggestions(
    data_source_id: uuid.UUID,
    study_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> list[TableSuggestionsOut]:
    service = _studies(principal, session, settings, client)
    return await service.suggestions(data_source_id, study_id)


@router.post("/catalog/study/{study_id}/decide", response_model=DecideOut)
async def decide_suggestions(
    data_source_id: uuid.UUID,
    study_id: uuid.UUID,
    body: DecideIn,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> DecideOut:
    """Aprova e rejeita sugestões (as aprovadas entram no catálogo, como se alguém digitasse)."""
    service = _studies(principal, session, settings, client)
    return await service.decide(data_source_id, study_id, body)


# --- Logos das empresas, vindas do banco (sem cadastro nem configuração) -------------------------


@router.get("/logos", response_model=LogosOut)
async def database_logos(
    data_source_id: uuid.UUID,
    principal: Creator,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    refresh: bool = False,
) -> LogosOut:
    """As logos das empresas deste banco para o editor escolher. Busca
    no banco quando ainda não há cópia (ou ela tem mais de um dia, ou com `refresh`)."""
    logos = DatabaseLogos(session, settings, principal.user, client)
    return logos_out(await logos.get(data_source_id, fetch=True, refresh=refresh))
