from fastapi import APIRouter, Response, status

from app.api.deps import (
    Client,
    CurrentPrincipal,
    DbSession,
    Limiter,
    SettingsDep,
    SystemSession,
)
from app.auth.http import clear_refresh_cookie, no_store, set_refresh_cookie, token_response
from app.auth.passwords import PasswordService
from app.auth.schemas import (
    ChangePasswordRequest,
    EmailRequest,
    MessageResponse,
    ResetPasswordRequest,
    ResetTokenInfo,
    TokenRequest,
    TokenResponse,
)
from app.core.rate_limit import (
    PASSWORD_CHANGE_PER_USER,
    PASSWORD_FORGOT_PER_EMAIL,
    PASSWORD_FORGOT_PER_IP,
    PASSWORD_RESET_PER_IP,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/password/forgot", status_code=status.HTTP_202_ACCEPTED, response_model=MessageResponse
)
async def forgot_password(
    body: EmailRequest,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> MessageResponse:
    await limiter.hit(PASSWORD_FORGOT_PER_IP, client.ip_address)
    await limiter.hit(PASSWORD_FORGOT_PER_EMAIL, body.email)
    await PasswordService(session, settings).request_reset(body.email, client)
    return MessageResponse(
        message="Se houver uma conta com este e-mail, enviamos um link para redefinir a senha."
    )


@router.post("/password/reset/check", response_model=ResetTokenInfo)
async def check_reset_token(
    body: TokenRequest,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> ResetTokenInfo:
    await limiter.hit(PASSWORD_RESET_PER_IP, client.ip_address)
    email = await PasswordService(session, settings).check_reset_token(body.token)
    return ResetTokenInfo(email=email)


@router.post("/password/reset", response_model=ResetTokenInfo)
async def reset_password(
    body: ResetPasswordRequest,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> ResetTokenInfo:
    await limiter.hit(PASSWORD_RESET_PER_IP, client.ip_address)
    email = await PasswordService(session, settings).reset_password(
        body.token, body.new_password, client
    )
    return ResetTokenInfo(email=email)


@router.post("/password/change", response_model=TokenResponse)
async def change_password(
    body: ChangePasswordRequest,
    response: Response,
    principal: CurrentPrincipal,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> TokenResponse:
    await limiter.hit(PASSWORD_CHANGE_PER_USER, str(principal.user.id))
    issued = await PasswordService(session, settings).change_password(
        principal.user, body.current_password, body.new_password, client
    )
    set_refresh_cookie(response, settings, issued)
    no_store(response)
    return token_response(issued)


@router.post("/sessions/revoke-all", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_all_sessions(
    response: Response,
    principal: CurrentPrincipal,
    session: DbSession,
    settings: SettingsDep,
    client: Client,
) -> None:
    await PasswordService(session, settings).revoke_all_sessions(principal.user, client)
    clear_refresh_cookie(response, settings)
