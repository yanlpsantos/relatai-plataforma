"""Detalhes HTTP da sessão: cookie de refresh, anti-CSRF e cabeçalhos de não-cache."""

from typing import Annotated

from fastapi import Cookie, Header, Response, status

from app.auth.schemas import TokenResponse
from app.auth.service import IssuedSession
from app.core.config import Settings
from app.core.errors import AppError

REFRESH_COOKIE = "relatai_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
CSRF_HEADER_VALUE = "relatai"

RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]
CsrfHeader = Annotated[str | None, Header(alias="X-Requested-With")]


class CsrfError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "csrf_check_failed"
    message = "Requisição recusada."


def check_csrf(value: str | None) -> None:
    # Rotas autenticadas por cookie exigem um cabeçalho customizado: navegadores só o enviam
    # entre origens após um preflight CORS, que a API não autoriza para origens desconhecidas.
    if value != CSRF_HEADER_VALUE:
        raise CsrfError()


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def set_refresh_cookie(response: Response, settings: Settings, issued: IssuedSession) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def cleared_cookie_header(settings: Settings) -> str:
    scratch = Response()
    clear_refresh_cookie(scratch, settings)
    return scratch.headers["set-cookie"]


def token_response(issued: IssuedSession) -> TokenResponse:
    return TokenResponse(access_token=issued.access_token, expires_in=issued.access_expires_in)
