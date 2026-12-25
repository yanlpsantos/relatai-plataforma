from fastapi import APIRouter, Response, status

from app.api.deps import Client, CurrentPrincipal, Limiter, SettingsDep, SystemSession
from app.auth.http import (
    CsrfHeader,
    RefreshCookie,
    check_csrf,
    clear_refresh_cookie,
    cleared_cookie_header,
    no_store,
    set_refresh_cookie,
    token_response,
)
from app.auth.schemas import (
    LoginRequest,
    MeResponse,
    OrganizationSummary,
    RoleSummary,
    TokenResponse,
)
from app.auth.service import AuthService
from app.core.errors import AuthenticationError
from app.core.rate_limit import LOGIN_PER_IP

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    response: Response,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    limiter: Limiter,
) -> TokenResponse:
    await limiter.hit(LOGIN_PER_IP, client.ip_address)
    issued = await AuthService(session, settings).login(body.email, body.password, client)
    set_refresh_cookie(response, settings, issued)
    no_store(response)
    return token_response(issued)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    response: Response,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    refresh_token: RefreshCookie = None,
    x_requested_with: CsrfHeader = None,
) -> TokenResponse:
    check_csrf(x_requested_with)
    try:
        if not refresh_token:
            raise AuthenticationError(
                "Sessão expirada. Faça login novamente.", code="invalid_session"
            )
        issued = await AuthService(session, settings).refresh(refresh_token, client)
    except AuthenticationError as exc:
        # Sessão inválida: instrui o navegador a descartar o cookie junto com o 401.
        exc.headers = {**(exc.headers or {}), "set-cookie": cleared_cookie_header(settings)}
        raise
    set_refresh_cookie(response, settings, issued)
    no_store(response)
    return token_response(issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    session: SystemSession,
    settings: SettingsDep,
    client: Client,
    refresh_token: RefreshCookie = None,
    x_requested_with: CsrfHeader = None,
) -> None:
    check_csrf(x_requested_with)
    await AuthService(session, settings).logout(refresh_token, client)
    clear_refresh_cookie(response, settings)


@router.get("/me", response_model=MeResponse)
async def me(principal: CurrentPrincipal, response: Response) -> MeResponse:
    no_store(response)
    user, org = principal.user, principal.organization
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        organization=OrganizationSummary(id=org.id, name=org.name, slug=org.slug),
        roles=[RoleSummary(key=r.key, name=r.name) for r in principal.roles],
        permissions=sorted(principal.permissions),
    )
