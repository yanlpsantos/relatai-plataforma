import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.auth.http import REFRESH_COOKIE
from app.auth.models import RefreshToken
from app.core.config import Settings
from app.organizations.models import Organization
from app.users.models import User
from tests.conftest import CSRF, TEST_CLIENT_IP, TEST_PASSWORD, UserFactory, auth_header, login


async def _audit(session: AsyncSession, action: str) -> list[AuditLog]:
    rows = await session.scalars(
        select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
    )
    return list(rows)


async def _refresh(client: AsyncClient, cookie: str | None = None) -> tuple[int, dict[str, Any]]:
    if cookie is not None:
        client.cookies.set(REFRESH_COOKIE, cookie)
    response = await client.post("/api/v1/auth/refresh", headers=CSRF)
    return response.status_code, response.json() if response.content else {}


# --- Login ---------------------------------------------------------------------------------


async def test_login_success_sets_hardened_refresh_cookie(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    user = await make_user()
    response = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 15 * 60
    assert response.headers["cache-control"] == "no-store"

    set_cookie = response.headers["set-cookie"].lower()
    assert f"{REFRESH_COOKIE}=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=strict" in set_cookie
    assert "path=/api/v1/auth" in set_cookie

    [event] = await _audit(session, "auth.login")
    assert event.outcome == "success"
    assert event.actor_user_id == user.id
    assert event.organization_id == user.organization_id
    assert str(event.ip_address) == TEST_CLIENT_IP
    assert event.request_id == response.headers["x-request-id"]


async def test_login_normalizes_email(client: AsyncClient, make_user: UserFactory) -> None:
    user = await make_user(email="maria.silva@example.com")
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "  Maria.Silva@EXAMPLE.com ", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    assert user.email == "maria.silva@example.com"


async def test_wrong_password_and_unknown_email_are_indistinguishable(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    user = await make_user()
    wrong = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": "senha-errada-123"}
    )
    unknown = await client.post(
        "/api/v1/auth/login", json={"email": "ninguem@example.com", "password": "qualquer-coisa"}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "invalid_credentials"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]

    events = await _audit(session, "auth.login")
    assert [e.details["reason"] for e in events] == ["wrong_password", "unknown_email"]
    assert all(e.outcome == "failure" for e in events)
    # A senha tentada nunca vai para a auditoria.
    assert all("password" not in e.details for e in events)


async def test_account_locks_after_max_attempts(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession, settings: Settings
) -> None:
    user = await make_user()
    for _ in range(settings.login_max_attempts):
        await client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": "senha-errada-123"}
        )

    # Mesmo com a senha correta, a conta bloqueada é recusada com o erro genérico.
    blocked = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert blocked.status_code == 401
    assert blocked.json()["error"]["code"] == "invalid_credentials"
    await session.refresh(user)
    assert user.locked_until is not None

    # Passado o bloqueio, o login volta a funcionar e zera o contador.
    user.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    await session.commit()
    ok = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert ok.status_code == 200
    await session.refresh(user)
    assert user.failed_login_attempts == 0
    assert user.locked_until is None


async def test_inactive_user_cannot_login(client: AsyncClient, make_user: UserFactory) -> None:
    user = await make_user(is_active=False)
    response = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 401


async def test_user_of_inactive_organization_cannot_login(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession, organization: Organization
) -> None:
    user = await make_user()
    organization.is_active = False
    await session.commit()
    response = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 401


async def test_validation_errors_do_not_echo_input(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/login", json={"email": "a@b.c", "password": ""})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert "input" not in str(body)


# --- Access token / me -----------------------------------------------------------------------


async def test_me_requires_token(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_me_returns_profile_roles_and_permissions(
    client: AsyncClient, make_user: UserFactory, organization: Organization
) -> None:
    user = await make_user(role="analyst")
    token = await login(client, user.email)

    response = await client.get("/api/v1/auth/me", headers=auth_header(token))
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == user.email
    assert body["organization"] == {
        "id": str(organization.id),
        "name": organization.name,
        "slug": organization.slug,
    }
    assert body["roles"] == [{"key": "analyst", "name": "Analista"}]
    assert "report:create" in body["permissions"]
    assert "datasource:manage" not in body["permissions"]


def _forge(
    settings: Settings, user: User, *, secret: str | None = None, **overrides: object
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, object] = {
        "sub": str(user.id),
        "org": str(user.organization_id),
        "sv": 0,
        "typ": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=5),
        "jti": uuid.uuid4().hex,
    }
    payload.update(overrides)
    return jwt.encode(payload, secret or settings.jwt_secret.get_secret_value(), algorithm="HS256")


async def test_rejects_expired_tampered_and_misdirected_tokens(
    client: AsyncClient, make_user: UserFactory, settings: Settings
) -> None:
    user = await make_user()
    past = datetime.now(UTC) - timedelta(minutes=10)
    bad_tokens = [
        _forge(settings, user, exp=past, iat=past - timedelta(minutes=5), nbf=past),
        _forge(settings, user, aud="outra-api"),
        _forge(settings, user, iss="outro-emissor"),
        _forge(settings, user, typ="refresh"),
        _forge(settings, user, org=str(uuid.uuid4())),  # organização trocada
        _forge(settings, user, sv=1),  # versão de sessão já revogada/inexistente
        _forge(settings, user, secret="segredo-de-um-atacante-com-32-chars!!"),
        "nao-e-um-jwt",
    ]
    for token in bad_tokens:
        response = await client.get("/api/v1/auth/me", headers=auth_header(token))
        assert response.status_code == 401, token


async def test_deactivating_user_revokes_access_immediately(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    user = await make_user()
    token = await login(client, user.email)
    assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 200

    user.is_active = False
    await session.commit()
    assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 401


# --- Refresh / logout ------------------------------------------------------------------------


async def test_refresh_requires_csrf_header(client: AsyncClient, make_user: UserFactory) -> None:
    user = await make_user()
    await login(client, user.email)
    response = await client.post("/api/v1/auth/refresh")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_check_failed"


async def test_refresh_without_cookie_is_401(client: AsyncClient) -> None:
    status, body = await _refresh(client)
    assert status == 401
    assert body["error"]["code"] == "invalid_session"


async def test_refresh_rotates_token(client: AsyncClient, make_user: UserFactory) -> None:
    user = await make_user()
    await login(client, user.email)
    first = client.cookies[REFRESH_COOKIE]

    status, body = await _refresh(client)
    assert status == 200
    second = client.cookies[REFRESH_COOKIE]
    assert second != first

    me = await client.get("/api/v1/auth/me", headers=auth_header(body["access_token"]))
    assert me.status_code == 200


async def test_reusing_rotated_token_within_grace_does_not_revoke_session(
    client: AsyncClient, make_user: UserFactory
) -> None:
    user = await make_user()
    await login(client, user.email)
    first = client.cookies[REFRESH_COOKIE]
    await _refresh(client)
    current = client.cookies[REFRESH_COOKIE]

    status, _ = await _refresh(client, cookie=first)  # outra aba com o cookie antigo
    assert status == 401

    status, _ = await _refresh(client, cookie=current)  # a sessão continua válida
    assert status == 200


async def test_reusing_rotated_token_after_grace_revokes_family(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    user = await make_user()
    await login(client, user.email)
    stolen = client.cookies[REFRESH_COOKIE]
    await _refresh(client)
    legit = client.cookies[REFRESH_COOKIE]

    # Simula o token roubado sendo reapresentado bem depois da rotação.
    old = await session.scalar(select(RefreshToken).where(RefreshToken.revoked_reason == "rotated"))
    assert old is not None
    old.revoked_at = datetime.now(UTC) - timedelta(minutes=10)
    await session.commit()

    status, _ = await _refresh(client, cookie=stolen)
    assert status == 401
    # Toda a família foi revogada: nem o token legítimo funciona mais.
    status, _ = await _refresh(client, cookie=legit)
    assert status == 401

    [event] = await _audit(session, "auth.refresh_reuse")
    assert event.outcome == "denied"
    assert event.actor_user_id == user.id


async def test_logout_revokes_refresh_token(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    user = await make_user()
    await login(client, user.email)
    token = client.cookies[REFRESH_COOKIE]

    response = await client.post("/api/v1/auth/logout", headers=CSRF)
    assert response.status_code == 204
    assert f'{REFRESH_COOKIE}=""' in response.headers["set-cookie"]

    status, _ = await _refresh(client, cookie=token)
    assert status == 401
    [event] = await _audit(session, "auth.logout")
    assert event.actor_user_id == user.id


async def test_refresh_denied_when_user_deactivated(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    user = await make_user()
    await login(client, user.email)
    user.is_active = False
    await session.commit()

    status, _ = await _refresh(client)
    assert status == 401
