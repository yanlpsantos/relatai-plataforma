from datetime import UTC, datetime

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError
from app.core.security import hash_password, validate_password_strength
from app.organizations.models import Organization
from app.permissions.service import assign_role
from app.users.models import User, normalize_email


def first_name(full_name: str) -> str:
    parts = full_name.split()
    return parts[0] if parts else full_name


def validated_email(email: str) -> str:
    """Normaliza e valida o formato do e-mail (sem consultar DNS)."""
    try:
        return normalize_email(validate_email(email.strip(), check_deliverability=False).normalized)
    except EmailNotValidError as exc:
        raise AppError("Informe um e-mail válido.", code="invalid_email") from exc


def validated_new_password(password: str, *, email: str) -> str:
    try:
        validate_password_strength(password, email=email)
    except ValueError as exc:
        raise AppError(str(exc), code="weak_password") from exc
    return password


async def create_user(
    session: AsyncSession,
    *,
    organization: Organization,
    email: str,
    full_name: str,
    password: str,
    role_keys: list[str],
    email_verified: bool = False,
) -> User:
    normalized = validated_email(email)
    validated_new_password(password, email=normalized)

    if await session.scalar(select(User.id).where(User.email == normalized)):
        raise ConflictError("Já existe um usuário com este e-mail.", code="email_taken")

    user = User(
        organization_id=organization.id,
        email=normalized,
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        email_verified_at=datetime.now(UTC) if email_verified else None,
    )
    session.add(user)
    await session.flush()
    for key in role_keys:
        await assign_role(session, user=user, role_key=key)
    return user
