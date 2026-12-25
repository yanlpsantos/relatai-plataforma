from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.auth.models import UserToken
from app.core.config import Environment, Settings
from app.organizations.models import Organization
from app.permissions.service import load_roles_and_permissions
from app.users.models import User
from tests.conftest import outbox, token_from

PASSWORD = "uma frase longa e segura"


def signup_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "full_name": "Joana Souza",
        "email": "joana@empresa.example.com",
        "password": PASSWORD,
        "organization_name": "Empresa Exemplo",
    }
    payload.update(overrides)
    return payload


async def signup(client: AsyncClient, **overrides: Any) -> Response:
    return await client.post("/api/v1/auth/signup", json=signup_payload(**overrides))


async def login_status(client: AsyncClient, email: str, password: str = PASSWORD) -> Response:
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def test_config_exposes_signup_flag(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/config")
    assert response.json() == {"signup_enabled": True, "dev_mailbox_url": None}


async def test_dev_mailbox_is_only_exposed_in_development(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    mailbox = {"dev_mailbox_url": "http://localhost:8025"}
    app.state.settings = settings.model_copy(update=mailbox)  # env=test
    assert (await client.get("/api/v1/auth/config")).json()["dev_mailbox_url"] is None

    app.state.settings = settings.model_copy(update={**mailbox, "env": Environment.DEVELOPMENT})
    assert (await client.get("/api/v1/auth/config")).json()["dev_mailbox_url"] == mailbox[
        "dev_mailbox_url"
    ]


async def test_signup_creates_organization_and_unverified_admin(
    client: AsyncClient, session: AsyncSession
) -> None:
    response = await signup(client, email="  Joana@Empresa.Example.com ")
    assert response.status_code == 202

    user = await session.scalar(select(User).where(User.email == "joana@empresa.example.com"))
    assert user is not None
    assert user.email_verified_at is None
    assert user.full_name == "Joana Souza"
    org = await session.get(Organization, user.organization_id)
    assert org is not None and org.name == "Empresa Exemplo"
    roles, _ = await load_roles_and_permissions(session, user)
    assert [r.key for r in roles] == ["admin"]

    [email] = await outbox(session)
    assert email.template == "verify_email"
    assert email.to_address == "joana@empresa.example.com"
    assert "http://app.test/verificar-email#token=" in (email.body_text or "")
    assert "Empresa Exemplo" in (email.body_html or "")

    event = await session.scalar(select(AuditLog).where(AuditLog.action == "auth.signup"))
    assert event is not None and event.outcome == "success"


async def test_same_organization_name_never_joins_existing_org(
    client: AsyncClient, session: AsyncSession
) -> None:
    await signup(client, email="a@empresa.example.com")
    await signup(client, email="b@empresa.example.com")
    orgs = (
        await session.scalars(select(Organization).where(Organization.name == "Empresa Exemplo"))
    ).all()
    assert len(orgs) == 2
    assert orgs[0].slug != orgs[1].slug


async def test_signup_with_existing_email_is_indistinguishable_and_warns_owner(
    client: AsyncClient, session: AsyncSession
) -> None:
    first = await signup(client)
    orgs_before = await session.scalar(select(func.count()).select_from(Organization))
    second = await signup(client, organization_name="Outra Empresa")

    assert second.status_code == first.status_code == 202
    assert second.json() == first.json()
    assert await session.scalar(select(func.count()).select_from(Organization)) == orgs_before

    warning = await outbox(session, template="account_exists")
    assert [e.to_address for e in warning] == ["joana@empresa.example.com"]
    assert "#token=" not in (warning[0].body_text or "")


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"password": "curta"}, 400, "weak_password"),
        ({"password": "joana@empresa-segura"}, 400, "weak_password"),
        ({"email": "nao-e-email"}, 400, "invalid_email"),
        ({"full_name": " x "}, 422, "validation_error"),
        ({"organization_name": ""}, 422, "validation_error"),
    ],
)
async def test_signup_validation(
    client: AsyncClient, overrides: dict[str, Any], status: int, code: str
) -> None:
    response = await signup(client, **overrides)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_weak_password_rejected_even_when_email_exists(
    client: AsyncClient, make_user: Any
) -> None:
    """A validação acontece antes da busca pelo e-mail: não dá para sondar contas assim."""
    user = await make_user()
    response = await signup(client, email=user.email, password="curta")
    assert response.status_code == 400


async def test_signup_can_be_disabled(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    app.state.settings = settings.model_copy(update={"signup_enabled": False})
    assert (await client.get("/api/v1/auth/config")).json()["signup_enabled"] is False
    response = await signup(client)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "signup_disabled"


async def test_unverified_account_cannot_login(client: AsyncClient) -> None:
    await signup(client)
    wrong = await login_status(client, "joana@empresa.example.com", "senha-errada-qualquer")
    assert wrong.status_code == 401  # senha errada não revela o estado da conta

    right = await login_status(client, "joana@empresa.example.com")
    assert right.status_code == 403
    assert right.json()["error"]["code"] == "email_not_verified"


async def test_verify_email_then_login(client: AsyncClient, session: AsyncSession) -> None:
    await signup(client)
    [email] = await outbox(session, template="verify_email")
    token = token_from(email)

    response = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert response.status_code == 200
    assert response.json() == {"status": "verified", "email": "joana@empresa.example.com"}
    assert (await login_status(client, "joana@empresa.example.com")).status_code == 200

    again = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert again.json()["status"] == "already_verified"


async def test_invalid_and_expired_links_are_rejected(
    client: AsyncClient, session: AsyncSession
) -> None:
    unknown = await client.post("/api/v1/auth/verify-email", json={"token": "x" * 43})
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "invalid_link"

    await signup(client)
    [email] = await outbox(session, template="verify_email")
    stored = await session.scalar(select(UserToken))
    assert stored is not None
    stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()

    expired = await client.post("/api/v1/auth/verify-email", json={"token": token_from(email)})
    assert expired.status_code == 400


async def test_resend_replaces_previous_link(client: AsyncClient, session: AsyncSession) -> None:
    await signup(client)
    response = await client.post(
        "/api/v1/auth/resend-verification", json={"email": "joana@empresa.example.com"}
    )
    assert response.status_code == 202

    first, second = await outbox(session, template="verify_email")
    old = await client.post("/api/v1/auth/verify-email", json={"token": token_from(first)})
    assert old.status_code == 400
    new = await client.post("/api/v1/auth/verify-email", json={"token": token_from(second)})
    assert new.json()["status"] == "verified"


async def test_resend_is_silent_for_unknown_or_verified_accounts(
    client: AsyncClient, session: AsyncSession, make_user: Any
) -> None:
    verified = await make_user()
    for email in ("ninguem@example.com", verified.email):
        response = await client.post("/api/v1/auth/resend-verification", json={"email": email})
        assert response.status_code == 202
    assert await outbox(session) == []


async def test_signup_is_rate_limited_per_ip(client: AsyncClient) -> None:
    statuses = [
        (await signup(client, email=f"pessoa{i}@empresa.example.com")).status_code for i in range(6)
    ]
    assert statuses[:5] == [202] * 5
    assert statuses[5] == 429


async def test_rate_limit_response_has_retry_after(client: AsyncClient) -> None:
    for _ in range(3):
        await signup(client)
    limited = await signup(client)  # 4ª tentativa com o mesmo e-mail na janela
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) > 0


async def test_user_supplied_text_is_escaped_in_html_email(
    client: AsyncClient, session: AsyncSession
) -> None:
    await signup(client, organization_name='<img src=x onerror="alert(1)">')
    [email] = await outbox(session)
    assert "<img src=x" not in (email.body_html or "")
    assert "&lt;img src=x" in (email.body_html or "")
