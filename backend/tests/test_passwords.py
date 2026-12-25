from datetime import UTC, datetime, timedelta

from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.auth.http import REFRESH_COOKIE
from app.auth.models import RefreshToken, UserToken
from tests.conftest import (
    CSRF,
    TEST_PASSWORD,
    UserFactory,
    auth_header,
    login,
    outbox,
    token_from,
)

NEW_PASSWORD = "outra frase bem comprida"


async def forgot(client: AsyncClient, email: str) -> Response:
    return await client.post("/api/v1/auth/password/forgot", json={"email": email})


async def reset(client: AsyncClient, token: str, password: str = NEW_PASSWORD) -> Response:
    return await client.post(
        "/api/v1/auth/password/reset", json={"token": token, "new_password": password}
    )


async def reset_link_for(client: AsyncClient, session: AsyncSession, email: str) -> str:
    await forgot(client, email)
    emails = await outbox(session, template="password_reset")
    return token_from(emails[-1])


async def actions(session: AsyncSession) -> list[tuple[str, str]]:
    rows = await session.execute(select(AuditLog.action, AuditLog.outcome).order_by(AuditLog.id))
    return [(a, o) for a, o in rows.all()]


# --- Esqueci minha senha ----------------------------------------------------------------------


async def test_forgot_password_is_indistinguishable(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    known = await forgot(client, user.email)
    unknown = await forgot(client, "ninguem@example.com")

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    [email] = await outbox(session, template="password_reset")
    assert email.to_address == user.email
    assert "http://app.test/redefinir-senha#token=" in (email.body_text or "")


async def test_forgot_password_ignores_inactive_users(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user(is_active=False)
    assert (await forgot(client, user.email)).status_code == 202
    assert await outbox(session) == []


async def test_forgot_password_is_rate_limited_per_email(
    client: AsyncClient, make_user: UserFactory
) -> None:
    user = await make_user()
    statuses = [(await forgot(client, user.email)).status_code for _ in range(4)]
    assert statuses == [202, 202, 202, 429]


# --- Redefinição -------------------------------------------------------------------------------


async def test_check_reset_token(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    token = await reset_link_for(client, session, user.email)

    ok = await client.post("/api/v1/auth/password/reset/check", json={"token": token})
    assert ok.status_code == 200
    assert ok.json() == {"email": user.email}

    bad = await client.post("/api/v1/auth/password/reset/check", json={"token": "y" * 43})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "invalid_link"


async def test_reset_password_changes_password_and_ends_every_session(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    old_access = await login(client, user.email)
    old_refresh = client.cookies[REFRESH_COOKIE]

    token = await reset_link_for(client, session, user.email)
    response = await reset(client, token)
    assert response.status_code == 200
    assert response.json() == {"email": user.email}

    # Senha nova vale, antiga não.
    assert (await login(client, user.email, NEW_PASSWORD)) != ""
    old = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert old.status_code == 401

    # Sessões anteriores morreram: access token recusado já, refresh revogado.
    me = await client.get("/api/v1/auth/me", headers=auth_header(old_access))
    assert me.status_code == 401
    client.cookies.set(REFRESH_COOKIE, old_refresh)
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401

    [notice] = await outbox(session, template="password_changed")
    assert notice.to_address == user.email
    assert ("auth.password_reset", "success") in await actions(session)


async def test_reset_link_is_single_use(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    token = await reset_link_for(client, session, user.email)
    assert (await reset(client, token)).status_code == 200
    again = await reset(client, token, "mais uma frase diferente")
    assert again.status_code == 400
    assert again.json()["error"]["code"] == "invalid_link"


async def test_weak_password_does_not_consume_link(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    token = await reset_link_for(client, session, user.email)
    weak = await reset(client, token, "curta")
    assert weak.status_code == 400
    assert weak.json()["error"]["code"] == "weak_password"
    assert (await reset(client, token)).status_code == 200


async def test_expired_or_superseded_links_are_rejected(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    first = await reset_link_for(client, session, user.email)
    second = await reset_link_for(client, session, user.email)
    assert (await reset(client, first)).status_code == 400  # substituído pelo pedido seguinte

    stored = await session.scalar(
        select(UserToken)
        .where(UserToken.purpose == "password_reset", UserToken.used_at.is_(None))
        .order_by(UserToken.created_at.desc(), UserToken.expires_at.desc())
    )
    assert stored is not None
    stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    assert (await reset(client, second)).status_code == 400


async def test_reset_unlocks_account_and_confirms_email(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user(email_verified=False)
    user.locked_until = datetime.now(UTC) + timedelta(minutes=10)
    await session.commit()

    token = await reset_link_for(client, session, user.email)
    assert (await reset(client, token)).status_code == 200
    await session.refresh(user)
    assert user.locked_until is None
    assert user.email_verified_at is not None
    assert await login(client, user.email, NEW_PASSWORD)


# --- Troca de senha (logado) e sessões ----------------------------------------------------------


async def change(
    client: AsyncClient, token: str, current: str, new: str = NEW_PASSWORD
) -> Response:
    return await client.post(
        "/api/v1/auth/password/change",
        json={"current_password": current, "new_password": new},
        headers=auth_header(token),
    )


async def test_change_password_requires_current_password(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    token = await login(client, user.email)

    wrong = await change(client, token, "senha-atual-errada")
    assert wrong.status_code == 400
    assert wrong.json()["error"]["code"] == "invalid_current_password"

    same = await change(client, token, TEST_PASSWORD, TEST_PASSWORD)
    assert same.json()["error"]["code"] == "same_password"
    assert ("auth.password_changed", "failure") in await actions(session)


async def test_change_password_keeps_only_the_new_session(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    other_device = await login(client, user.email)
    other_refresh = client.cookies[REFRESH_COOKIE]
    this_device = await login(client, user.email)

    response = await change(client, this_device, TEST_PASSWORD)
    assert response.status_code == 200
    new_access = response.json()["access_token"]
    new_refresh = client.cookies[REFRESH_COOKIE]
    assert new_refresh != other_refresh

    assert (await client.get("/api/v1/auth/me", headers=auth_header(new_access))).status_code == 200
    for old in (other_device, this_device):
        assert (await client.get("/api/v1/auth/me", headers=auth_header(old))).status_code == 401

    active = await session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
        )
    )
    assert len(active.all()) == 1
    assert len(await outbox(session, template="password_changed")) == 1


async def test_revoke_all_sessions(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    user = await make_user()
    token = await login(client, user.email)
    refresh = client.cookies[REFRESH_COOKIE]

    response = await client.post("/api/v1/auth/sessions/revoke-all", headers=auth_header(token))
    assert response.status_code == 204
    assert f'{REFRESH_COOKIE}=""' in response.headers["set-cookie"]

    assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 401
    client.cookies.set(REFRESH_COOKIE, refresh)
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401
    assert ("auth.sessions_revoked", "success") in await actions(session)

    # Um login novo depois disso funciona normalmente.
    fresh = await login(client, user.email)
    assert (await client.get("/api/v1/auth/me", headers=auth_header(fresh))).status_code == 200
    await session.refresh(user)
    assert user.session_version == 1
