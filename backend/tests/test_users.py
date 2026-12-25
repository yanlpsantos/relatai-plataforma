import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError
from app.organizations.models import Organization
from app.organizations.service import get_or_create_organization, slugify
from app.permissions.service import load_roles_and_permissions
from app.users.service import create_user


async def test_create_user_normalizes_email_and_assigns_roles(
    session: AsyncSession, organization: Organization
) -> None:
    user = await create_user(
        session,
        organization=organization,
        email="Joana.Souza@Example.com",
        full_name="  Joana Souza ",
        password="senha-forte-o-bastante",
        role_keys=["analyst"],
    )
    assert user.email == "joana.souza@example.com"
    assert user.full_name == "Joana Souza"
    assert user.password_hash.startswith("$argon2id$")
    roles, _ = await load_roles_and_permissions(session, user)
    assert [r.key for r in roles] == ["analyst"]


@pytest.mark.parametrize(
    ("email", "password", "code"),
    [
        ("nao-e-email", "senha-forte-o-bastante", "invalid_email"),
        ("valido@example.com", "curta", "weak_password"),
    ],
)
async def test_create_user_validates_input(
    session: AsyncSession, organization: Organization, email: str, password: str, code: str
) -> None:
    with pytest.raises(AppError) as exc:
        await create_user(
            session,
            organization=organization,
            email=email,
            full_name="X",
            password=password,
            role_keys=[],
        )
    assert exc.value.code == code


async def test_email_is_globally_unique(session: AsyncSession, organization: Organization) -> None:
    async def create(email: str) -> None:
        await create_user(
            session,
            organization=organization,
            email=email,
            full_name="A",
            password="senha-forte-o-bastante",
            role_keys=[],
        )

    await create("dup@example.com")
    with pytest.raises(ConflictError):
        await create("DUP@example.com")


def test_slugify_handles_accents() -> None:
    assert slugify("Organização Demo & Cia.") == "organizacao-demo-cia"
    assert slugify("!!!") == "organizacao"


async def test_get_or_create_organization_is_idempotent(session: AsyncSession) -> None:
    first = await get_or_create_organization(session, "Grupo Exemplo Único")
    second = await get_or_create_organization(session, "Grupo Exemplo Único")
    assert first.id == second.id
