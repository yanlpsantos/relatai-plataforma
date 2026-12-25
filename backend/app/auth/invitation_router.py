"""Aceitar um convite (sem login): conferir o link e criar a senha."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import Client, Limiter, SystemSession
from app.auth.schemas import ResetPasswordRequest, TokenRequest
from app.core.rate_limit import INVITATION_ACCEPT_PER_IP
from app.users.admin import InvitationService

router = APIRouter(prefix="/auth/invitation", tags=["auth"])


class InvitationInfo(BaseModel):
    email: str
    full_name: str
    organization_name: str


class AcceptedInvitation(BaseModel):
    email: str


@router.post("/check", response_model=InvitationInfo)
async def check_invitation(
    body: TokenRequest, session: SystemSession, client: Client, limiter: Limiter
) -> InvitationInfo:
    await limiter.hit(INVITATION_ACCEPT_PER_IP, client.ip_address)
    invitation = await InvitationService(session).check(body.token)
    return InvitationInfo(
        email=invitation.email,
        full_name=invitation.full_name,
        organization_name=invitation.organization_name,
    )


@router.post("/accept", response_model=AcceptedInvitation)
async def accept_invitation(
    body: ResetPasswordRequest, session: SystemSession, client: Client, limiter: Limiter
) -> AcceptedInvitation:
    """Cria a senha e confirma o e-mail; depois é só entrar."""
    await limiter.hit(INVITATION_ACCEPT_PER_IP, client.ip_address)
    email = await InvitationService(session).accept(body.token, body.new_password, client)
    return AcceptedInvitation(email=email)
