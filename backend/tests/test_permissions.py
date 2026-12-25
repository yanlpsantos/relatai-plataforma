from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal, require_permission
from app.audit.models import AuditLog, AuditOutcome
from app.audit.service import record_event
from app.core.errors import NotFoundError
from app.organizations.models import Organization
from app.permissions.catalog import PERMISSION_DESCRIPTIONS, SYSTEM_ROLES, Permission
from app.permissions.models import PermissionRecord, Role, RolePermission, UserRole
from app.permissions.service import assign_role, load_roles_and_permissions
from tests.conftest import UserFactory, auth_header, login


async def test_database_permissions_match_code_catalog(session: AsyncSession) -> None:
    """Ao adicionar uma permissão no catálogo, é preciso criar a migração correspondente."""
    rows = (
        await session.execute(select(PermissionRecord.code, PermissionRecord.description))
    ).all()
    assert dict(rows) == {p.value: d for p, d in PERMISSION_DESCRIPTIONS.items()}
    assert set(PERMISSION_DESCRIPTIONS) == set(Permission)


async def test_system_roles_match_code_catalog(session: AsyncSession) -> None:
    rows = (
        await session.execute(
            select(Role.key, RolePermission.permission_code)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .where(Role.organization_id.is_(None), Role.is_system.is_(True))
        )
    ).all()
    in_db: dict[str, set[str]] = {}
    for key, code in rows:
        in_db.setdefault(key, set()).add(code)
    expected = {
        role.value: {p.value for p in perms} for role, (_, _, perms) in SYSTEM_ROLES.items()
    }
    assert in_db == expected


@pytest.fixture
def guarded_app(app: FastAPI) -> FastAPI:
    @app.post("/api/v1/_test/reports")
    async def create_report(
        principal: Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))],
    ) -> dict[str, str]:
        return {"organization_id": str(principal.organization_id)}

    return app


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [("admin", 200), ("developer", 200), ("analyst", 200), ("viewer", 403), (None, 403)],
)
async def test_require_permission_by_role(
    guarded_app: FastAPI,
    client: AsyncClient,
    make_user: UserFactory,
    role: str | None,
    expected_status: int,
) -> None:
    user = await make_user(role=role)
    token = await login(client, user.email)
    response = await client.post("/api/v1/_test/reports", headers=auth_header(token))
    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["error"]["details"] == {"missing_permissions": ["report:create"]}


async def test_roles_from_other_organization_are_ignored(
    session: AsyncSession, make_user: UserFactory
) -> None:
    other_org = Organization(name="Outra Empresa", slug="outra-empresa-rbac")
    session.add(other_org)
    await session.flush()
    foreign_role = Role(organization_id=other_org.id, key="super", name="Super")
    session.add(foreign_role)
    await session.flush()
    session.add(RolePermission(role_id=foreign_role.id, permission_code="datasource:manage"))

    user = await make_user(role="viewer")
    # Vínculo inválido inserido diretamente (bypass do serviço), como faria um bug.
    session.add(UserRole(user_id=user.id, role_id=foreign_role.id))
    await session.flush()

    roles, permissions = await load_roles_and_permissions(session, user)
    assert [r.key for r in roles] == ["viewer"]
    assert permissions == {"report:run", "report:export"}


async def test_assign_role_refuses_role_of_other_organization(
    session: AsyncSession, make_user: UserFactory
) -> None:
    other_org = Organization(name="Terceira Empresa", slug="terceira-empresa-rbac")
    session.add(other_org)
    await session.flush()
    session.add(Role(organization_id=other_org.id, key="exclusivo", name="Exclusivo"))
    await session.flush()

    user = await make_user(role=None)
    with pytest.raises(NotFoundError):
        await assign_role(session, user=user, role_key="exclusivo")


async def test_audit_log_is_append_only(session: AsyncSession) -> None:
    entry = await record_event(
        session,
        action="test.event",
        outcome=AuditOutcome.SUCCESS,
        organization_id=None,
        actor_user_id=None,
    )
    await session.flush()

    statements = (
        "UPDATE audit_logs SET action = 'adulterado' WHERE id = :id",
        "DELETE FROM audit_logs WHERE id = :id",
    )
    # O papel da aplicação nem tem permissão de alterar ou apagar.
    for statement in statements:
        savepoint = await session.begin_nested()
        with pytest.raises(DBAPIError, match="permission denied for table audit_logs"):
            await session.execute(text(statement), {"id": entry.id})
        await savepoint.rollback()

    # E nem o dono das tabelas: o gatilho barra.
    await session.execute(text("RESET ROLE"))
    for statement in statements:
        savepoint = await session.begin_nested()
        with pytest.raises(DBAPIError, match="append-only"):
            await session.execute(text(statement), {"id": entry.id})
        await savepoint.rollback()

    # A rotina de retenção (com o dono) declara a intenção explicitamente.
    await session.execute(text("SET LOCAL relatai.audit_retention = 'on'"))
    await session.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": entry.id})
    await session.execute(text("SET LOCAL ROLE relatai_app"))
    assert await session.get(AuditLog, entry.id, populate_existing=True) is None
