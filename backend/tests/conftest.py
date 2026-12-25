"""Infraestrutura de testes.

- Banco: PostgreSQL real (`RELATAI_TEST_DATABASE_URL`, padrão relatai_test em localhost), recriado
  no início da sessão com as MIGRAÇÕES REAIS do Alembic.
- Isolamento: cada teste roda dentro de uma transação desfeita ao final; os `commit()` dos
  serviços viram savepoints (`join_transaction_mode="create_savepoint"`).
"""

import asyncio
import os
import re
import socket
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import (
    EXAMPLE_ENCRYPTION_KEY,
    AIProviderKind,
    EmailBackend,
    Environment,
    Settings,
)
from app.core.security import hash_password
from app.db import tenancy
from app.mail.models import EmailOutbox
from app.main import create_app
from app.organizations.models import Organization
from app.permissions.service import assign_role
from app.users.models import User

TEST_DATABASE_URL = os.environ.get(
    "RELATAI_TEST_DATABASE_URL",
    "postgresql+asyncpg://relatai:relatai@localhost:5432/relatai_test",
)
TEST_PASSWORD = "senha-de-teste-segura"
TEST_CLIENT_IP = "203.0.113.10"
BACKEND_DIR = Path(__file__).resolve().parents[1]

# Hash calculado uma vez: Argon2 é lento de propósito.
_TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)


def _reset_and_migrate(url: str) -> None:
    async def reset() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset())
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = url
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        _env_file=None,
        env=Environment.TEST,
        database_url=TEST_DATABASE_URL,
        jwt_secret="test-jwt-secret-with-more-than-32-characters",
        cookie_secure=False,
        cors_origins=[],
        login_max_attempts=3,
        login_lockout_minutes=15,
        refresh_reuse_grace_seconds=30,
        log_level="WARNING",
        app_base_url="http://app.test",
        email_backend=EmailBackend.MEMORY,
        email_dispatcher_enabled=False,
        signup_enabled=True,
        rate_limit_enabled=True,
        encryption_key=EXAMPLE_ENCRYPTION_KEY,
        # Nos testes o banco fictício de RH é acessado via localhost (fora do Docker).
        datasource_allow_loopback=True,
        datasource_connect_timeout_seconds=3,
        # Os testes nunca chamam uma IA de verdade (mesmo com a chave no .env do container).
        ai_provider=AIProviderKind.NONE,
        ai_api_key=None,
        ai_model=None,
        ai_fallback_model=None,
        ai_base_url=None,
        copilot_daily_limit=20,
    )


@pytest.fixture(scope="session")
def migrated_database(settings: Settings) -> str:
    _reset_and_migrate(settings.database_url)
    return settings.database_url


@pytest.fixture(scope="session")
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def connection(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    async with engine.connect() as conn:
        transaction = await conn.begin()
        # Como a aplicação: papel sem posse das tabelas, sujeito à RLS (app/db/tenancy.py).
        await conn.execute(text("SET LOCAL ROLE relatai_app"))
        try:
            yield conn
        finally:
            await transaction.rollback()


@pytest.fixture
def session_factory(connection: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )


@pytest.fixture
async def session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    # O que o teste prepara e confere direto no banco vê todas as organizações; as requisições
    # à API abrem as próprias sessões, com o escopo de quem está logado.
    async with session_factory(info=tenancy.scope_info(tenancy.SYSTEM)) as s:
        yield s


@pytest.fixture
def app(settings: Settings, session_factory: async_sessionmaker[AsyncSession]) -> FastAPI:
    application = create_app(settings)
    # O lifespan não roda sob ASGITransport; injetamos a fábrica ligada à transação do teste.
    application.state.session_factory = session_factory
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, client=(TEST_CLIENT_IP, 50000))
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
async def organization(session: AsyncSession) -> Organization:
    org = Organization(name="Empresa Teste", slug=f"empresa-{uuid.uuid4().hex[:8]}")
    session.add(org)
    await session.flush()
    return org


UserFactory = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(session: AsyncSession, organization: Organization) -> UserFactory:
    async def factory(
        *,
        role: str | None = "admin",
        email: str | None = None,
        org: Organization | None = None,
        is_active: bool = True,
        email_verified: bool = True,
        full_name: str = "Pessoa de Teste",
    ) -> User:
        user = User(
            organization_id=(org or organization).id,
            email=email or f"user-{uuid.uuid4().hex[:8]}@example.com",
            full_name=full_name,
            password_hash=_TEST_PASSWORD_HASH,
            is_active=is_active,
            email_verified_at=datetime.now(UTC) if email_verified else None,
        )
        session.add(user)
        await session.flush()
        if role:
            await assign_role(session, user=user, role_key=role)
        await session.commit()
        return user

    return factory


async def login(client: AsyncClient, email: str, password: str = TEST_PASSWORD) -> str:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    token: str = response.json()["access_token"]
    return token


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


CSRF = {"X-Requested-With": "relatai"}


async def outbox(session: AsyncSession, *, template: str | None = None) -> list[EmailOutbox]:
    stmt = select(EmailOutbox).order_by(EmailOutbox.created_at, EmailOutbox.id)
    if template:
        stmt = stmt.where(EmailOutbox.template == template)
    return list(await session.scalars(stmt.execution_options(populate_existing=True)))


def token_from(email: EmailOutbox) -> str:
    match = re.search(r"#token=([A-Za-z0-9_-]+)", email.body_text or "")
    assert match, "link com token não encontrado no e-mail"
    return match.group(1)


def _dotenv(key: str) -> str | None:
    """Lê uma chave do .env da raiz (testes rodados fora do container)."""
    path = BACKEND_DIR.parent / ".env"
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return None


@pytest.fixture(scope="session")
def hr_demo() -> dict[str, object]:
    """Conexão com o banco fictício de RH (integração real). Pula se não estiver configurado."""
    password = os.environ.get("HR_DEMO_READER_PASSWORD") or _dotenv("HR_DEMO_READER_PASSWORD")
    if not password:
        pytest.skip("HR_DEMO_READER_PASSWORD não configurada (banco fictício de RH)")
    return {
        "kind": "postgresql",
        "host": os.environ.get("RELATAI_TEST_HR_DEMO_HOST", "localhost"),
        "port": int(os.environ.get("RELATAI_TEST_HR_DEMO_PORT", "5433")),
        "database": "hr_demo",
        "username": "relatai_reader",
        "password": password,
    }


# --- O mesmo banco fictício de RH em outros bancos (make demo-<banco>) -------------------------


@dataclass(frozen=True)
class DemoEngine:
    kind: str
    host: str
    port: int
    database: str
    reader_password: str
    owner: str
    owner_password: str

    def connection(self, **overrides: Any) -> dict[str, Any]:
        """Dados de conexão (formato da API) com o usuário somente leitura."""
        return {
            "kind": self.kind,
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "username": "relatai_reader",
            "password": self.reader_password,
            **overrides,
        }


# Servidor (serviço do docker compose), porta, banco (no Oracle, o serviço) e dono das tabelas.
DEMO_ENGINES: dict[str, tuple[str, int, str, str]] = {
    "mysql": ("hr-demo-mysql", 3306, "hr_demo", "hr_owner"),
    "mariadb": ("hr-demo-mariadb", 3306, "hr_demo", "hr_owner"),
    "sqlserver": ("hr-demo-sqlserver", 1433, "hr_demo", "hr_owner"),
    "oracle": ("hr-demo-oracle", 1521, "FREEPDB1", "hr"),
}


@pytest.fixture(scope="session", params=list(DEMO_ENGINES))
def demo_engine(request: pytest.FixtureRequest) -> DemoEngine:
    """Cada banco extra ligado (make demo-<banco>); os desligados são pulados."""
    return demo_engine_for(request.param)


@pytest.fixture(scope="session")
def sqlserver_demo() -> DemoEngine:
    """Só o SQL Server fictício (make demo-sqlserver); pulado se desligado."""
    return demo_engine_for("sqlserver")


@pytest.fixture(scope="session")
def erp_demo(hr_demo: dict[str, Any]) -> dict[str, Any]:
    """O banco fictício no estilo de um ERP (docker/hr-demo/init/04-erp.sh)."""
    return {**hr_demo, "database": "erp_demo"}


def demo_engine_for(kind: str) -> DemoEngine:
    default_host, default_port, database, owner = DEMO_ENGINES[kind]
    host = os.environ.get(f"RELATAI_TEST_HR_{kind.upper()}_HOST", default_host)
    port = int(os.environ.get(f"RELATAI_TEST_HR_{kind.upper()}_PORT", str(default_port)))
    reader_password = os.environ.get("HR_DEMO_READER_PASSWORD") or _dotenv(
        "HR_DEMO_READER_PASSWORD"
    )
    if not reader_password:
        pytest.skip("HR_DEMO_READER_PASSWORD não configurada (banco fictício de RH)")
    try:
        socket.create_connection((host, port), timeout=1).close()
    except OSError:
        pytest.skip(f"{kind}: banco fictício desligado (suba com `make demo-{kind}`)")
    owner_password = (
        os.environ.get("HR_DEMO_OWNER_PASSWORD") or _dotenv("HR_DEMO_OWNER_PASSWORD") or "hr_owner"
    )
    return DemoEngine(kind, host, port, database, reader_password, owner, owner_password)
