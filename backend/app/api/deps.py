"""Dependências das rotas: configuração, sessão, principal autenticado e permissões."""

import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.rate_limit import RateLimiter
from app.core.security import InvalidTokenError, decode_access_token
from app.db import tenancy
from app.organizations.models import Organization
from app.permissions.catalog import Permission
from app.permissions.service import RoleInfo, load_roles_and_permissions
from app.users.models import User


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """Sessão da requisição. Começa sem ver nada; `get_current_principal` dá o escopo da
    organização de quem está logado (ver app/db/tenancy.py)."""
    async with request.app.state.session_factory() as session:
        yield session


async def get_system_db(request: Request) -> AsyncIterator[AsyncSession]:
    """Sessão que vê todas as organizações: só para rotas sem login (entrar, cadastro, links de
    e-mail), que ainda não sabem de qual organização é o pedido."""
    async with request.app.state.session_factory(
        info=tenancy.scope_info(tenancy.SYSTEM)
    ) as session:
        yield session


def get_client_info(request: Request) -> ClientInfo:
    return ClientInfo(
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def get_rate_limiter(request: Request) -> RateLimiter:
    settings: Settings = request.app.state.settings
    return RateLimiter(request.app.state.session_factory, enabled=settings.rate_limit_enabled)


SettingsDep = Annotated[Settings, Depends(get_settings)]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
DbSession = Annotated[AsyncSession, Depends(get_db)]
SystemSession = Annotated[AsyncSession, Depends(get_system_db)]
Client = Annotated[ClientInfo, Depends(get_client_info)]

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class Principal:
    user: User
    organization: Organization
    roles: tuple[RoleInfo, ...]
    permissions: frozenset[str]

    @property
    def organization_id(self) -> uuid.UUID:
        return self.organization.id

    def has(self, permission: Permission) -> bool:
        return permission.value in self.permissions


async def get_current_principal(
    request: Request,
    session: DbSession,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError()
    try:
        claims = decode_access_token(settings, credentials.credentials)
    except InvalidTokenError:
        raise AuthenticationError("Token inválido ou expirado.", code="invalid_token") from None

    # Quem é a pessoa ainda não diz a organização: lido com escopo de sistema e, logo abaixo,
    # a sessão passa a ver só a organização dela.
    tenancy.set_scope(session, tenancy.SYSTEM)
    user = await session.get(User, claims.user_id)
    # O estado é revalidado a cada requisição: desativar usuário/organização tem efeito imediato.
    if user is None or not user.is_active or user.organization_id != claims.organization_id:
        raise AuthenticationError("Token inválido ou expirado.", code="invalid_token")
    if claims.session_version != user.session_version:
        raise AuthenticationError("Sessão encerrada. Faça login novamente.", code="invalid_token")
    organization = await session.get(Organization, user.organization_id)
    if organization is None or not organization.is_active:
        raise AuthenticationError("Token inválido ou expirado.", code="invalid_token")

    tenancy.set_scope(session, tenancy.organization(organization.id))
    # Trabalho que continua depois da resposta (andamento em streaming) abre a própria sessão.
    request.state.organization_id = organization.id
    roles, permissions = await load_roles_and_permissions(session, user)
    return Principal(
        user=user, organization=organization, roles=tuple(roles), permissions=permissions
    )


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]


def require_permission(
    *required: Permission,
) -> Callable[[Principal], Coroutine[Any, Any, Principal]]:
    """Dependência que exige TODAS as permissões informadas.

    Uso: `principal: Annotated[Principal, Depends(require_permission(Permission.REPORT_CREATE))]`
    """

    async def dependency(principal: CurrentPrincipal) -> Principal:
        missing = [p.value for p in required if not principal.has(p)]
        if missing:
            raise PermissionDeniedError(details={"missing_permissions": missing})
        return principal

    return dependency
