"""Pessoas da organização (tela “Usuários”, permissão `user:manage`)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import Client, DbSession, Limiter, Principal, SettingsDep, require_permission
from app.audit.service import ClientInfo
from app.core.config import Settings
from app.core.rate_limit import INVITATION_SEND_PER_USER
from app.permissions.catalog import Permission
from app.users.admin import Member, UserAdminService
from app.users.schemas import InviteRequest, MemberOut, RoleChangeRequest, RoleOut

router = APIRouter(prefix="/users", tags=["users"])

Manager = Annotated[Principal, Depends(require_permission(Permission.USER_MANAGE))]


def _service(
    principal: Principal, session: DbSession, settings: Settings, client: ClientInfo
) -> UserAdminService:
    return UserAdminService(session, settings, principal.user, client)


def _out(member: Member, principal: Principal) -> MemberOut:
    user = member.user
    return MemberOut(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        roles=[RoleOut(key=r.key, name=r.name, description=r.description) for r in member.roles],
        status=member.status,
        is_you=user.id == principal.user.id,
        last_login_at=user.last_login_at,
        invited_at=user.invited_at,
        invite_expires_at=member.invite_expires_at,
    )


@router.get("", response_model=list[MemberOut])
async def list_members(
    principal: Manager, session: DbSession, settings: SettingsDep, client: Client
) -> list[MemberOut]:
    members = await _service(principal, session, settings, client).members()
    return [_out(m, principal) for m in members]


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    principal: Manager, session: DbSession, settings: SettingsDep, client: Client
) -> list[RoleOut]:
    roles = await _service(principal, session, settings, client).roles()
    return [RoleOut(key=r.key, name=r.name, description=r.description) for r in roles]


@router.post("/invitations", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def invite(
    body: InviteRequest,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> MemberOut:
    """Convida uma pessoa: ela recebe um e-mail com o link para criar a senha."""
    await limiter.hit(INVITATION_SEND_PER_USER, str(principal.user.id))
    service = _service(principal, session, settings, client)
    user = await service.invite(body.full_name, body.email, body.role)
    return _out(await service.member(user.id), principal)


@router.post("/{user_id}/invitation", response_model=MemberOut)
async def resend_invitation(
    user_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> MemberOut:
    """Manda um link novo (o anterior deixa de valer)."""
    await limiter.hit(INVITATION_SEND_PER_USER, str(principal.user.id))
    service = _service(principal, session, settings, client)
    await service.resend(user_id)
    return _out(await service.member(user_id), principal)


@router.delete("/{user_id}/invitation", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_invitation(
    user_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> None:
    """Cancela um convite não aceito (a conta, nunca usada, é apagada)."""
    await _service(principal, session, settings, client).cancel(user_id)


@router.put("/{user_id}/role", response_model=MemberOut)
async def change_role(
    user_id: uuid.UUID,
    body: RoleChangeRequest,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> MemberOut:
    service = _service(principal, session, settings, client)
    await service.change_role(user_id, body.role)
    return _out(await service.member(user_id), principal)


@router.post("/{user_id}/deactivate", response_model=MemberOut)
async def deactivate(
    user_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> MemberOut:
    """Desativa e encerra na hora todas as sessões da pessoa."""
    service = _service(principal, session, settings, client)
    await service.deactivate(user_id)
    return _out(await service.member(user_id), principal)


@router.post("/{user_id}/activate", response_model=MemberOut)
async def activate(
    user_id: uuid.UUID,
    principal: Manager,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> MemberOut:
    service = _service(principal, session, settings, client)
    await service.activate(user_id)
    return _out(await service.member(user_id), principal)
