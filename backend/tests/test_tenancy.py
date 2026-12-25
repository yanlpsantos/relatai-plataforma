"""Isolamento entre organizações no PostgreSQL (RLS) e o papel da aplicação.

Os testes de sempre já rodam como `relatai_app` (ver conftest): aqui, a barreira em si — uma
consulta **sem** filtro de organização só enxerga o que o escopo da sessão permite.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import exc, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.models import UserToken
from app.datasources.models import DataSource
from app.db import tenancy
from app.organizations.models import Organization
from app.permissions.models import Role
from app.users.models import User
from tests.conftest import UserFactory


async def test_toda_tabela_de_organizacao_tem_rls(session: AsyncSession) -> None:
    """Uma migração nova com `organization_id` precisa da política (ver a migração 0022)."""
    rows = await session.execute(
        text(
            """
            SELECT c.relname, c.relrowsecurity,
                   EXISTS (SELECT 1 FROM pg_policies p WHERE p.tablename = c.relname)
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND EXISTS (
                SELECT 1 FROM information_schema.columns col
                WHERE col.table_schema = 'public' AND col.table_name = c.relname
                  AND col.column_name = 'organization_id'
            )
            """
        )
    )
    unprotected = [name for name, rls, policy in rows if not (rls and policy)]
    assert unprotected == []
    role = (
        await session.execute(
            text(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user"
            )
        )
    ).one()
    assert tuple(role) == ("relatai_app", False, False)


@pytest.fixture
async def two_orgs(
    session: AsyncSession, make_user: UserFactory, organization: Organization
) -> tuple[User, User]:
    other = Organization(name="Outra", slug=f"outra-{uuid.uuid4().hex[:8]}")
    session.add(other)
    await session.flush()
    mine = await make_user()
    theirs = await make_user(org=other)
    session.add(Role(organization_id=other.id, key="rh", name="RH", description=""))
    await session.commit()
    return mine, theirs


async def _scoped(
    session_factory: async_sessionmaker[AsyncSession], scope: tenancy.Scope
) -> AsyncSession:
    return session_factory(info=tenancy.scope_info(scope))


async def test_escopo_da_organizacao_ve_so_a_dela(
    session_factory: async_sessionmaker[AsyncSession], two_orgs: tuple[User, User]
) -> None:
    mine, theirs = two_orgs
    async with await _scoped(session_factory, tenancy.organization(mine.organization_id)) as scoped:
        # Consultas SEM filtro de organização (o “erro no código”): o banco filtra.
        users = set(await scoped.scalars(select(User.id)))
        assert mine.id in users and theirs.id not in users
        orgs = list(await scoped.scalars(select(Organization.id)))
        assert orgs == [mine.organization_id]
        assert await scoped.get(User, theirs.id) is None
        # Papéis de sistema aparecem; os de outra organização, não.
        keys = set(await scoped.scalars(select(Role.key)))
        assert {"admin", "viewer"} <= keys and "rh" not in keys
        # Gravar em nome de outra organização é recusado pelo banco.
        scoped.add(
            DataSource(
                id=uuid.uuid4(),
                organization_id=theirs.organization_id,
                name="Intrusa",
                kind="postgresql",
                host="db.example.com",
                port=5432,
                database="x",
                username="x",
                password_encrypted="x",
                created_by=mine.id,
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await scoped.flush()


async def test_tabelas_dependentes_seguem_o_usuario(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    two_orgs: tuple[User, User],
) -> None:
    mine, theirs = two_orgs
    for user in (mine, theirs):
        session.add(
            UserToken(
                user_id=user.id,
                purpose="invitation",
                token_hash=uuid.uuid4().hex * 2,
                email=user.email,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    await session.commit()
    async with await _scoped(session_factory, tenancy.organization(mine.organization_id)) as scoped:
        owners = set(await scoped.scalars(select(UserToken.user_id)))
        assert owners == {mine.id}


async def test_sem_escopo_nao_ve_nada_e_sistema_ve_tudo(
    session_factory: async_sessionmaker[AsyncSession], two_orgs: tuple[User, User]
) -> None:
    mine, theirs = two_orgs
    async with await _scoped(session_factory, tenancy.NONE) as blind:
        assert list(await blind.scalars(select(User.id))) == []
        assert list(await blind.scalars(select(Organization.id))) == []
    async with await _scoped(session_factory, tenancy.SYSTEM) as system:
        users = set(await system.scalars(select(User.id)))
        assert {mine.id, theirs.id} <= users
        # `elevated` abre o escopo só dentro do bloco.
        tenancy.set_scope(system, tenancy.organization(mine.organization_id))
        with tenancy.elevated(system):
            assert theirs.id in set(await system.scalars(select(User.id)))
        assert theirs.id not in set(await system.scalars(select(User.id)))


async def test_tabelas_novas_ja_nascem_com_permissao(session: AsyncSession) -> None:
    """Default privileges: uma tabela criada pelo dono (migração futura) já é usável pela
    aplicação — sem precisar lembrar do GRANT."""
    await session.execute(text("RESET ROLE"))
    await session.execute(text("CREATE TABLE tenancy_probe (id integer PRIMARY KEY)"))
    await session.execute(text("SET LOCAL ROLE relatai_app"))
    await session.execute(text("INSERT INTO tenancy_probe VALUES (1)"))
    assert (await session.execute(text("SELECT count(*) FROM tenancy_probe"))).scalar() == 1
    # Mas não pode mudar a estrutura (só o dono).
    savepoint = await session.begin_nested()
    with pytest.raises(DBAPIError, match="must be owner"):
        await session.execute(text("ALTER TABLE tenancy_probe ADD COLUMN x integer"))
    await savepoint.rollback()


def test_conexao_que_caiu_nao_trava_o_rollback() -> None:
    """Se o banco cai no meio da transação, ler a conexão no rollback dá erro: o esquecimento
    do escopo não pode propagar esse erro (ele travava o servidor)."""

    class Dead:
        @property
        def info(self) -> dict[str, object]:
            raise exc.PendingRollbackError("invalid transaction")

    tenancy._forget(Dead())  # type: ignore[arg-type]
