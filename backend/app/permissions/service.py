import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.permissions.models import Role, RolePermission, UserRole
from app.users.models import User


@dataclass(frozen=True, slots=True, order=True)
class RoleInfo:
    key: str
    name: str


async def load_roles_and_permissions(
    session: AsyncSession, user: User
) -> tuple[list[RoleInfo], frozenset[str]]:
    """Papéis e permissões efetivas do usuário.

    Só considera papéis de sistema ou da própria organização do usuário — um vínculo com papel de
    outra organização (que não deveria existir) é ignorado.
    """
    rows = (
        await session.execute(
            select(Role.key, Role.name, RolePermission.permission_code)
            .join(UserRole, UserRole.role_id == Role.id)
            .outerjoin(RolePermission, RolePermission.role_id == Role.id)
            .where(
                UserRole.user_id == user.id,
                or_(Role.organization_id.is_(None), Role.organization_id == user.organization_id),
            )
        )
    ).all()
    roles = sorted({RoleInfo(key, name) for key, name, _ in rows})
    permissions = frozenset(code for _, _, code in rows if code is not None)
    return roles, permissions


async def assign_role(
    session: AsyncSession,
    *,
    user: User,
    role_key: str,
    granted_by: uuid.UUID | None = None,
) -> Role:
    role = await session.scalar(
        select(Role)
        .where(
            Role.key == role_key,
            or_(Role.organization_id.is_(None), Role.organization_id == user.organization_id),
        )
        # Um papel da organização com a mesma chave tem precedência sobre o de sistema.
        .order_by(Role.organization_id.is_(None))
        .limit(1)
    )
    if role is None:
        raise NotFoundError(f"Papel '{role_key}' não encontrado.", code="role_not_found")

    existing = await session.get(UserRole, (user.id, role.id))
    if existing is None:
        session.add(UserRole(user_id=user.id, role_id=role.id, granted_by=granted_by))
        await session.flush()
    return role
