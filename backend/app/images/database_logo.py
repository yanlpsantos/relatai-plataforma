"""A logo da empresa vem do banco de dados do cliente — sem cadastro e sem configuração.

Sistemas de RH guardam a logo de cada empresa numa tabela (ex.: `cad_logo`: uma linha por
empresa, com a imagem num campo binário). Quando alguém pede a logo — ao Copilot (“coloque a
logo da empresa no fundo do relatório”) ou no editor —, o RelatAI:

1. acha a tabela da logo no catálogo do banco do relatório (`find_place`): um campo binário numa
   tabela ou campo com “logo” no nome (`cad_logo`/`im_logo`, “Logos das empresas”); fotos e
   assinaturas ficam de fora;
2. lê só esse campo (conexão somente leitura, até 50 linhas), converte qualquer imagem comum
   (BMP, PNG, JPEG, GIF, TIFF) para PNG reduzido e guarda uma cópia na biblioteca de imagens — os
   relatórios, o PDF e os envios agendados usam a cópia, sem ir ao banco a cada página;
3. dá a cada logo o nome da empresa, pela ligação do campo da empresa no catálogo (`cad_logo` →
   Empresas: o nome fantasia); sem ligação, “Empresa 1”.

As cópias valem por um dia; depois disso (ou com `refresh`), a próxima vez busca de novo.
"""

import hashlib
import io
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from sqlalchemy import Column, LargeBinary, MetaData, Select, Table, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.catalog.naming import label_key
from app.connectors.base import DatabaseConnector
from app.connectors.session import ConnectorError, open_connection
from app.copilot.logos import CompanyLogos, Logo
from app.core.config import Settings
from app.datasources.models import DataSource
from app.datasources.service import DataSourceService, run_connector
from app.images.models import DatabaseLogo, OrganizationImage
from app.query_engine.compiler import sql_type
from app.users.models import User

MAX_LOGOS = 50
MAX_SOURCE_BYTES = 10 * 1024 * 1024  # a imagem no banco (BMP pode ser grande)
MAX_SIDE = 1200  # pixels: a cópia é reduzida até aqui
FRESH_FOR = timedelta(days=1)
QUERY_TIMEOUT_SECONDS = 30
_NAME_WORDS = ("nome fantasia", "apelido", "nome", "razao social", "descricao")
# “logo” vale muito; “log” no fim de um nome técnico (EMPLOG, IMGLOG) vale um pouco.
_LOGO = re.compile(r"logo")
_LOG = re.compile(r"(^|[^a-z])log|log($|[^a-z])|^log")
_NOT_LOGO = re.compile(r"foto|fotograf|assinatura|anexo|documento|digital")


class NotALogoError(ValueError):
    pass


@dataclass(frozen=True)
class PngImage:
    data: bytes
    width: int
    height: int


def to_png(raw: bytes) -> PngImage:
    """Qualquer imagem comum (BMP, PNG, JPEG, GIF, TIFF) → PNG, reduzida até 1200 px."""
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise NotALogoError("vazia ou grande demais")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            source.load()
            image = source.convert("RGBA" if "A" in source.getbands() else "RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise NotALogoError("não é uma imagem") from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return PngImage(out.getvalue(), image.width, image.height)


# --- Onde está a logo -------------------------------------------------------------------------


@dataclass(frozen=True)
class LogoPlace:
    table: CatalogTable
    image_column: str
    key_column: str | None

    @property
    def origin(self) -> str:
        return f"{self.table.schema_name}.{self.table.name}.{self.image_column}"

    @property
    def table_ref(self) -> str:
        return f"{self.table.schema_name}.{self.table.name}"


def _logo_score(text: str) -> int:
    key = label_key(text)
    if _NOT_LOGO.search(key):
        return -10
    return 5 if _LOGO.search(key) else 3 if _LOG.search(key) else 0


async def find_place(session: AsyncSession, data_source_id: uuid.UUID) -> LogoPlace | None:
    """A tabela e o campo da logo no catálogo do banco (só o catálogo; nada vai ao banco)."""
    rows = (
        await session.execute(
            select(CatalogTable, CatalogColumn)
            .join(CatalogColumn, CatalogColumn.table_id == CatalogTable.id)
            .where(
                CatalogTable.data_source_id == data_source_id,
                CatalogTable.removed_at.is_(None),
                CatalogColumn.removed_at.is_(None),
            )
        )
    ).all()
    tables: dict[uuid.UUID, CatalogTable] = {}
    columns: dict[uuid.UUID, list[CatalogColumn]] = {}
    for table, column in rows:
        tables[table.id] = table
        columns.setdefault(table.id, []).append(column)
    best: tuple[int, str, LogoPlace] | None = None
    for table_id, table in tables.items():
        table_score = _logo_score(f"{table.name} {table.label or ''} {table.description or ''}")
        for column in columns[table_id]:
            if column.logical_type != "binary":
                continue
            score = table_score + _logo_score(f"{column.name} {column.label or ''}")
            if score < 5:
                continue
            keys = [
                c.name
                for c in sorted(columns[table_id], key=lambda c: c.position)
                if c.primary_key and c.logical_type != "binary"
            ]
            company = next((k for k in keys if "emp" in k.casefold()), keys[0] if keys else None)
            place = LogoPlace(table, column.name, company)
            candidate = (score, place.origin, place)
            if best is None or (candidate[0], candidate[1]) > (best[0], best[1]):
                best = candidate
    return best[2] if best else None


# --- Saída da API -------------------------------------------------------------------------------


class LogoOut(BaseModel):
    key: str
    label: str
    image_id: uuid.UUID


class LogosOut(BaseModel):
    # De onde vêm (ex.: "erp.cad_logo"); None = o banco não tem uma tabela de logo.
    origin: str | None
    problem: str | None
    logos: list[LogoOut]


def logos_out(found: CompanyLogos) -> LogosOut:
    return LogosOut(
        origin=found.origin,
        problem=found.problem,
        logos=[
            LogoOut(key=logo.key, label=logo.label, image_id=uuid.UUID(logo.image_id))
            for logo in found.items
        ],
    )


# --- Busca no banco do cliente ----------------------------------------------------------------


def _read(connector: DatabaseConnector, query: Select[Any]) -> list[tuple[Any, ...]]:
    with open_connection(connector) as conn:
        return [tuple(row) for row in conn.execute(query)]


class DatabaseLogos:
    """As logos de um banco de dados, para o Copilot e o editor."""

    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.user = user
        self.organization_id = user.organization_id
        self.client = client
        self.sources = DataSourceService(session, settings, user, client)

    async def get(
        self, data_source_id: uuid.UUID, *, fetch: bool, refresh: bool = False
    ) -> CompanyLogos:
        """As logos do banco. `fetch`: busca no banco se ainda não há cópia (ou ela tem mais de
        um dia, ou `refresh`); sem `fetch`, só o que já está guardado."""
        data_source = await self.sources.get(data_source_id)
        place = await find_place(self.session, data_source.id)
        if place is None:
            return CompanyLogos()
        cached = list(
            await self.session.scalars(
                select(DatabaseLogo).where(
                    DatabaseLogo.data_source_id == data_source.id,
                    DatabaseLogo.origin == place.origin,
                )
            )
        )
        stale = not cached or min(r.refreshed_at for r in cached) < datetime.now(UTC) - FRESH_FOR
        if fetch and (refresh or stale):
            try:
                cached = await self._fetch(data_source, place)
            except ConnectorError as exc:
                return _logos(place, cached, f"não foi possível ler o banco ({exc.message})")
            if not cached:
                return _logos(place, cached, "nenhuma imagem válida na tabela")
        return _logos(place, cached, None)

    async def _fetch(self, data_source: DataSource, place: LogoPlace) -> list[DatabaseLogo]:
        parts: list[Column[Any]] = [Column(place.image_column, LargeBinary())]
        key_kind = "text"
        if place.key_column:
            key_kind = (
                await self.session.scalar(
                    select(CatalogColumn.logical_type).where(
                        CatalogColumn.table_id == place.table.id,
                        CatalogColumn.name == place.key_column,
                    )
                )
            ) or "text"
            parts.append(Column(place.key_column, sql_type(key_kind)))
        remote = Table(place.table.name, MetaData(), *parts, schema=place.table.schema_name)
        image = remote.c[place.image_column]
        if place.key_column:
            key = remote.c[place.key_column]
            query = select(key, image).where(image.is_not(None)).order_by(key)
        else:
            query = select(image).where(image.is_not(None))
        connector = self.sources.connector_for(data_source, query_timeout=QUERY_TIMEOUT_SECONDS)
        rows = await run_connector(_read, connector, query.limit(MAX_LOGOS))
        found = [(_text(r[0]), r[1]) for r in rows] if place.key_column else [("", rows[0][0])]
        if not rows:
            found = []
        names = await self._names(data_source, place, [k for k, _ in found])

        old = {
            row.key_value: row
            for row in await self.session.scalars(
                select(DatabaseLogo).where(DatabaseLogo.data_source_id == data_source.id)
            )
        }
        now = datetime.now(UTC)
        kept: list[DatabaseLogo] = []
        for key_value, raw in found:
            try:
                png = to_png(bytes(raw) if raw is not None else b"")
            except NotALogoError:
                continue
            label = names.get(key_value) or (f"Empresa {key_value}" if key_value else "Empresa")
            stored = await self._image(png, f"Logo — {label}")
            row = old.pop(key_value, None) or DatabaseLogo(
                organization_id=self.organization_id,
                data_source_id=data_source.id,
                key_value=key_value,
            )
            row.origin, row.label, row.image_id, row.refreshed_at = (
                place.origin,
                label[:120],
                stored.id,
                now,
            )
            self.session.add(row)
            kept.append(row)
        for gone in old.values():  # sumiu do banco: a imagem fica (relatórios prontos usam)
            await self.session.delete(gone)
        await record_event(
            self.session,
            action="logo.fetched",
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.user.id,
            resource_type="data_source",
            resource_id=str(data_source.id),
            client=self.client,
            details={"data_source": data_source.name, "origin": place.origin, "logos": len(kept)},
        )
        await self.session.commit()
        return kept

    async def _names(
        self, data_source: DataSource, place: LogoPlace, keys: list[str]
    ) -> dict[str, str]:
        """O nome de cada empresa, pela ligação do campo da empresa no catálogo (se houver)."""
        if not place.key_column or not keys:
            return {}
        link = await self.session.scalar(
            select(CatalogRelationship).where(
                CatalogRelationship.from_table_id == place.table.id,
                CatalogRelationship.enabled.is_(True),
                CatalogRelationship.removed_at.is_(None),
                CatalogRelationship.from_columns == [place.key_column],
            )
        )
        target = await self.session.get(CatalogTable, link.to_table_id) if link else None
        if link is None or target is None:
            return {}
        columns = list(
            await self.session.scalars(
                select(CatalogColumn).where(
                    CatalogColumn.table_id == target.id,
                    CatalogColumn.removed_at.is_(None),
                    CatalogColumn.enabled.is_(True),
                )
            )
        )
        texts = [c for c in columns if c.logical_type == "text"]
        shown = next(
            (c for word in _NAME_WORDS for c in texts if label_key(c.label or "").startswith(word)),
            texts[0] if texts else None,
        )
        target_key = next((c for c in columns if c.name == link.to_columns[0]), None)
        if shown is None or target_key is None:
            return {}
        remote = Table(
            target.name,
            MetaData(),
            Column(target_key.name, sql_type(target_key.logical_type)),
            Column(shown.name, sql_type("text")),
            schema=target.schema_name,
        )
        connector = self.sources.connector_for(data_source, query_timeout=QUERY_TIMEOUT_SECONDS)
        try:
            rows = await run_connector(
                _read, connector, select(remote.c[target_key.name], remote.c[shown.name])
            )
        except ConnectorError:
            return {}
        return {_text(key): str(name).strip() for key, name in rows if name and _text(key) in keys}

    async def _image(self, png: PngImage, name: str) -> OrganizationImage:
        digest = hashlib.sha256(png.data).hexdigest()
        existing = await self.session.scalar(
            select(OrganizationImage).where(
                OrganizationImage.organization_id == self.organization_id,
                OrganizationImage.sha256 == digest,
                OrganizationImage.archived_at.is_(None),
            )
        )
        if existing is not None:
            existing.name = name[:120]
            return existing
        image = OrganizationImage(
            organization_id=self.organization_id,
            name=name[:120],
            content_type="image/png",
            size=len(png.data),
            width=png.width,
            height=png.height,
            sha256=digest,
            data=png.data,
            created_by=self.user.id,
        )
        self.session.add(image)
        await self.session.flush()
        return image


def _logos(place: LogoPlace, rows: list[DatabaseLogo], problem: str | None) -> CompanyLogos:
    ordered = sorted(rows, key=lambda row: _natural(row.key_value))
    return CompanyLogos(
        origin=place.table_ref,
        items=tuple(Logo(row.key_value, row.label, str(row.image_id)) for row in ordered),
        problem=problem,
    )


def _text(value: Any) -> str:
    """O valor do campo da empresa como texto (1 e 1.0 viram “1”)."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if hasattr(value, "normalize") and not isinstance(value, str):  # Decimal
        value = value.normalize()
        value = int(value) if value == value.to_integral_value() else value
    return str(value).strip()


def _natural(key: str) -> tuple[int, str]:
    """“2” antes de “10”."""
    return (int(key), "") if key.isdigit() else (10**9, key)
