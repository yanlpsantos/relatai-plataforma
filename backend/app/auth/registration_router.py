from fastapi import APIRouter, status

from app.api.deps import Client, Limiter, SettingsDep, SystemSession
from app.auth.registration import RegistrationService, SignupData
from app.auth.schemas import (
    AuthConfigResponse,
    EmailRequest,
    MessageResponse,
    SignupRequest,
    TokenRequest,
    VerifyEmailResponse,
)
from app.core.rate_limit import (
    RESEND_VERIFICATION_PER_EMAIL,
    RESEND_VERIFICATION_PER_IP,
    SIGNUP_PER_EMAIL,
    SIGNUP_PER_IP,
    VERIFY_PER_IP,
)

router = APIRouter(prefix="/auth", tags=["auth"])

CHECK_INBOX = "Se os dados estiverem corretos, você receberá um e-mail com as próximas instruções."


@router.get("/config", response_model=AuthConfigResponse)
async def auth_config(settings: SettingsDep) -> AuthConfigResponse:
    """Configuração pública usada pelas telas de acesso."""
    return AuthConfigResponse(
        signup_enabled=settings.signup_enabled,
        dev_mailbox_url=settings.dev_mailbox_url if settings.is_development else None,
    )


@router.post("/signup", status_code=status.HTTP_202_ACCEPTED, response_model=MessageResponse)
async def signup(
    body: SignupRequest,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> MessageResponse:
    await limiter.hit(SIGNUP_PER_IP, client.ip_address)
    await limiter.hit(SIGNUP_PER_EMAIL, body.email)
    await RegistrationService(session, settings).signup(
        SignupData(
            full_name=body.full_name,
            email=body.email,
            password=body.password,
            organization_name=body.organization_name,
        ),
        client,
    )
    return MessageResponse(message=CHECK_INBOX)


@router.post("/verify-email", response_model=VerifyEmailResponse)
async def verify_email(
    body: TokenRequest,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> VerifyEmailResponse:
    await limiter.hit(VERIFY_PER_IP, client.ip_address)
    result, email = await RegistrationService(session, settings).verify_email(body.token, client)
    return VerifyEmailResponse(status=result.value, email=email)


@router.post(
    "/resend-verification", status_code=status.HTTP_202_ACCEPTED, response_model=MessageResponse
)
async def resend_verification(
    body: EmailRequest,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> MessageResponse:
    await limiter.hit(RESEND_VERIFICATION_PER_IP, client.ip_address)
    await limiter.hit(RESEND_VERIFICATION_PER_EMAIL, body.email)
    await RegistrationService(session, settings).resend_verification(body.email, client)
    return MessageResponse(message=CHECK_INBOX)
