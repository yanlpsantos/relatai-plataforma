"""Pessoas da organização — convites, papel, desativar e reativar."""

from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.auth.models import UserToken
from app.organizations.models import Organization
from app.permissions.models import Role, RolePermission, UserRole
from app.users.models import User
from tests.conftest import (
    TEST_PASSWORD,
    UserFactory,
    auth_header,
    login,
    outbox,
    token_from,
)

NEW_PASSWORD = "uma frase bem comprida de convite"
URL = "/api/v1/users"


async def invite(
    client: AsyncClient, token: str, email: str = "nova@example.com", role: str = "analyst"
) -> Response:
    return await client.post(
        f"{URL}/invitations",
        json={"full_name": "  Maria   da Silva ", "email": email, "role": role},
        headers=auth_header(token),
    )


async def members(client: AsyncClient, token: str) -> list[dict[str, Any]]:
    response = await client.get(URL, headers=auth_header(token))
    assert response.status_code == 200, response.text
    result: list[dict[str, Any]] = response.json()
    return result


async def invite_link(session: AsyncSession) -> str:
    return token_from((await outbox(session, template="invitation"))[-1])


async def accept(client: AsyncClient, token: str, password: str = NEW_PASSWORD) -> Response:
    return await client.post(
        "/api/v1/auth/invitation/accept", json={"token": token, "new_password": password}
    )


async def actions(session: AsyncSession) -> list[str]:
    return list(await session.scalars(select(AuditLog.action).order_by(AuditLog.id)))


async def test_convidar_aceitar_e_entrar(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory, organization: Organization
) -> None:
    admin = await make_user(full_name="Ana Admin")
    token = await login(client, admin.email)

    response = await invite(client, token, email=" Nova@Example.com ")
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["full_name"] == "Maria da Silva"
    assert created["email"] == "nova@example.com"
    assert created["status"] == "invited"
    assert [r["key"] for r in created["roles"]] == ["analyst"]
    assert created["invite_expires_at"] is not None

    [email] = await outbox(session, template="invitation")
    assert email.to_address == "nova@example.com"
    assert email.subject == "Seu convite para o RelatAI"
    body = email.body_text or ""
    assert "Ana Admin convidou você" in body and organization.name in body
    assert "http://app.test/convite#token=" in body
    link = token_from(email)

    # Antes de aceitar, ninguém entra (a senha da conta é impossível de adivinhar).
    assert (
        await client.post(
            "/api/v1/auth/login", json={"email": "nova@example.com", "password": NEW_PASSWORD}
        )
    ).status_code == 401

    check = await client.post("/api/v1/auth/invitation/check", json={"token": link})
    assert check.json() == {
        "email": "nova@example.com",
        "full_name": "Maria da Silva",
        "organization_name": organization.name,
    }
    weak = await accept(client, link, "curta")
    assert weak.json()["error"]["code"] == "weak_password"
    assert (await accept(client, link)).json() == {"email": "nova@example.com"}
    # O link é de uso único.
    assert (await accept(client, link)).json()["error"]["code"] == "invalid_link"

    new_token = await login(client, "nova@example.com", NEW_PASSWORD)
    me = (await client.get("/api/v1/auth/me", headers=auth_header(new_token))).json()
    assert me["organization"]["id"] == str(organization.id)
    assert [r["key"] for r in me["roles"]] == ["analyst"]
    listed = {m["email"]: m for m in await members(client, token)}
    assert listed["nova@example.com"]["status"] == "active"
    assert listed[admin.email]["is_you"] is True
    assert {"user.invited", "user.invitation_accepted"} <= set(await actions(session))


async def test_convite_vencido_reenviar_e_cancelar(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    token = await login(client, (await make_user()).email)
    user_id = (await invite(client, token)).json()["id"]
    old = await invite_link(session)

    # Vencido: a tela mostra e o link não vale.
    await session.execute(
        update(UserToken).values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await session.commit()
    [listed] = [m for m in await members(client, token) if m["id"] == user_id]
    assert listed["status"] == "invite_expired"
    checked = await client.post("/api/v1/auth/invitation/check", json={"token": old})
    assert checked.json()["error"]["message"].startswith("Este convite não vale mais")

    resent = await client.post(f"{URL}/{user_id}/invitation", headers=auth_header(token))
    assert resent.json()["status"] == "invited"
    new = await invite_link(session)
    assert new != old
    assert (await accept(client, old)).status_code == 400

    canceled = await client.delete(f"{URL}/{user_id}/invitation", headers=auth_header(token))
    assert canceled.status_code == 204
    assert await session.scalar(select(User).where(User.email == "nova@example.com")) is None
    assert (await accept(client, new)).status_code == 400
    assert "user.invitation_canceled" in await actions(session)


async def test_regras_do_convite(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    admin = await make_user()
    other = await make_user(role="viewer")
    token = await login(client, admin.email)

    taken = await invite(client, token, email=other.email)
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "email_taken")
    bad_role = await invite(client, token, role="dono")
    assert bad_role.json()["error"]["code"] == "role_not_found"
    bad_email = await invite(client, token, email="sem-arroba")
    assert bad_email.json()["error"]["code"] == "invalid_email"
    # Quem já aceitou não tem convite para reenviar nem cancelar.
    for method in ("post", "delete"):
        response = await client.request(
            method, f"{URL}/{other.id}/invitation", headers=auth_header(token)
        )
        assert response.json()["error"]["code"] == "not_invited"


async def test_trocar_papel_desativar_e_reativar(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    admin = await make_user()
    viewer = await make_user(role="viewer")
    token = await login(client, admin.email)
    viewer_token = await login(client, viewer.email)

    changed = await client.put(
        f"{URL}/{viewer.id}/role", json={"role": "analyst"}, headers=auth_header(token)
    )
    assert [r["key"] for r in changed.json()["roles"]] == ["analyst"]
    # As permissões valem na hora (são relidas a cada requisição).
    me = (await client.get("/api/v1/auth/me", headers=auth_header(viewer_token))).json()
    assert "report:create" in me["permissions"]

    off = await client.post(f"{URL}/{viewer.id}/deactivate", headers=auth_header(token))
    assert off.json()["status"] == "inactive"
    # Sessões encerradas na hora e o login recusado.
    assert (
        await client.get("/api/v1/auth/me", headers=auth_header(viewer_token))
    ).status_code == 401
    refused = await client.post(
        "/api/v1/auth/login", json={"email": viewer.email, "password": TEST_PASSWORD}
    )
    assert refused.status_code == 401

    on = await client.post(f"{URL}/{viewer.id}/activate", headers=auth_header(token))
    assert on.json()["status"] == "active"
    await login(client, viewer.email)
    assert {"user.role_changed", "user.deactivated", "user.activated"} <= set(
        await actions(session)
    )


async def test_sempre_sobra_um_administrador(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    admin = await make_user()
    second = await make_user()
    token = await login(client, admin.email)
    headers = auth_header(token)

    # Ninguém muda o próprio papel nem se desativa.
    own = await client.put(f"{URL}/{admin.id}/role", json={"role": "viewer"}, headers=headers)
    assert own.json()["error"]["code"] == "self_change"
    self_off = await client.post(f"{URL}/{admin.id}/deactivate", headers=headers)
    assert self_off.json()["error"]["code"] == "self_change"

    # Com dois administradores, um pode deixar de ser; o último, não.
    demoted = await client.put(f"{URL}/{second.id}/role", json={"role": "viewer"}, headers=headers)
    assert demoted.status_code == 200
    promoted = await client.put(f"{URL}/{second.id}/role", json={"role": "admin"}, headers=headers)
    assert promoted.status_code == 200
    second_token = await login(client, second.email)
    off = await client.post(f"{URL}/{admin.id}/deactivate", headers=auth_header(second_token))
    assert off.status_code == 200
    # Agora `second` é o único administrador ativo: um convite pendente de administrador não conta.
    await invite(client, second_token, email="futuro-admin@example.com", role="admin")
    pending = next(m for m in await members(client, second_token) if m["status"] == "invited")
    assert pending["roles"][0]["key"] == "admin"
    reactivated = await client.post(f"{URL}/{admin.id}/activate", headers=auth_header(second_token))
    assert reactivated.status_code == 200
    # Reativado, `admin` volta a contar; sozinho de novo, `second` não pode ser rebaixado.
    admin_token = await login(client, admin.email)
    await client.post(f"{URL}/{second.id}/deactivate", headers=auth_header(admin_token))
    last = await client.put(
        f"{URL}/{second.id}/role", json={"role": "viewer"}, headers=auth_header(admin_token)
    )
    assert last.status_code == 200  # `second` está desativado: não é administrador ativo
    alone = await client.post(f"{URL}/{admin.id}/deactivate", headers=auth_header(admin_token))
    assert alone.json()["error"]["code"] == "self_change"


async def test_ultimo_administrador_nao_perde_o_papel(
    client: AsyncClient, make_user: UserFactory, session: AsyncSession
) -> None:
    admin = await make_user()
    helper = await make_user(role="viewer")
    # Um papel personalizado com user:manage (ex.: RH) não pode tirar o último administrador.
    role = Role(organization_id=admin.organization_id, key="rh", name="RH", description="")
    session.add(role)
    await session.flush()
    session.add(RolePermission(role_id=role.id, permission_code="user:manage"))
    session.add(UserRole(user_id=helper.id, role_id=role.id))
    await session.commit()
    token = await login(client, helper.email)

    demote = await client.put(
        f"{URL}/{admin.id}/role", json={"role": "viewer"}, headers=auth_header(token)
    )
    assert (demote.status_code, demote.json()["error"]["code"]) == (409, "last_admin")
    off = await client.post(f"{URL}/{admin.id}/deactivate", headers=auth_header(token))
    assert off.json()["error"]["code"] == "last_admin"
    roles = [
        r["key"] for r in (await client.get(f"{URL}/roles", headers=auth_header(token))).json()
    ]
    assert roles == ["admin", "developer", "analyst", "viewer", "rh"]


async def test_acesso_e_isolamento(
    client: AsyncClient, session: AsyncSession, make_user: UserFactory
) -> None:
    analyst = await make_user(role="analyst")
    token = await login(client, analyst.email)
    denied = await client.get(URL, headers=auth_header(token))
    assert denied.status_code == 403
    assert (await invite(client, token)).status_code == 403

    # Outra organização: a pessoa não aparece e não pode ser mexida.
    other_org = Organization(name="Outra", slug="outra-empresa")
    session.add(other_org)
    await session.flush()
    stranger = await make_user(org=other_org, role="viewer")
    admin_token = await login(client, (await make_user()).email)
    assert stranger.email not in {m["email"] for m in await members(client, admin_token)}
    response = await client.post(
        f"{URL}/{stranger.id}/deactivate", headers=auth_header(admin_token)
    )
    assert response.status_code == 404


async def test_lista_em_ordem_alfabetica(client: AsyncClient, make_user: UserFactory) -> None:
    """Ordem do dicionário: acento e maiúscula não jogam ninguém para o fim da lista."""
    admin = await make_user(full_name="Zélia Souza")
    for name in ("bruno Lima", "Álvaro Dias", "Ana Paula"):
        await make_user(full_name=name, role="viewer")
    names = [m["full_name"] for m in await members(client, await login(client, admin.email))]
    assert names == ["Álvaro Dias", "Ana Paula", "bruno Lima", "Zélia Souza"]
