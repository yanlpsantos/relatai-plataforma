"""O que todo trabalho do robô usa: o erro explicado, como o robô aparece na auditoria e quem
está pedindo (com as permissões de agora)."""

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.core.config import Settings
from app.jobs.models import Job
from app.organizations.models import Organization
from app.permissions.catalog import Permission
from app.permissions.service import load_roles_and_permissions
from app.users.models import User

# Como o robô aparece na auditoria (o ator continua sendo a pessoa).
ROBOT = ClientInfo(ip_address=None, user_agent="RelatAI (robô)")


class JobError(Exception):
    """Falha explicada em português. `retry`: vale tentar de novo mais tarde."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.retry = retry


Handler = Callable[[AsyncSession, Settings, Job], Awaitable[dict[str, Any]]]


async def acting_user(
    session: AsyncSession, job: Job, *required: Permission
) -> tuple[User, frozenset[str]]:
    """Quem pediu o trabalho, se ainda pode fazê-lo."""
    user = await session.get(User, job.created_by) if job.created_by else None
    organization = await session.get(Organization, job.organization_id)
    if user is None or not user.is_active or organization is None or not organization.is_active:
        raise JobError("Quem criou este trabalho não está mais ativo no RelatAI.")
    _, permissions = await load_roles_and_permissions(session, user)
    missing = [p.value for p in required if p.value not in permissions]
    if missing:
        raise JobError("Quem criou este trabalho não tem mais permissão para isso.")
    return user, permissions
