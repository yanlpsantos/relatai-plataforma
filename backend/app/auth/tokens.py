"""Emissão e consumo de tokens de uso único enviados por e-mail."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.auth.models import UserToken
from app.core.security import generate_opaque_token, hash_opaque_token
from app.users.models import User


class TokenPurpose(StrEnum):
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"  # noqa: S105
    INVITATION = "invitation"


class TokenState(StrEnum):
    VALID = "valid"
    USED = "used"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


async def issue_token(
    session: AsyncSession,
    *,
    user: User,
    purpose: TokenPurpose,
    ttl: timedelta,
    client: ClientInfo | None = None,
) -> str:
    """Cria um token novo e invalida os anteriores do mesmo propósito ainda não usados."""
    now = datetime.now(UTC)
    await session.execute(
        update(UserToken)
        .where(
            UserToken.user_id == user.id,
            UserToken.purpose == purpose.value,
            UserToken.used_at.is_(None),
            UserToken.expires_at > now,
        )
        .values(expires_at=now)
    )
    raw = generate_opaque_token()
    session.add(
        UserToken(
            user_id=user.id,
            purpose=purpose.value,
            token_hash=hash_opaque_token(raw),
            email=user.email,
            expires_at=now + ttl,
            ip_address=client.ip_address if client else None,
        )
    )
    await session.flush()
    return raw


async def find_token(
    session: AsyncSession, raw: str, purpose: TokenPurpose, *, lock: bool = False
) -> tuple[TokenState, UserToken | None]:
    stmt = select(UserToken).where(
        UserToken.token_hash == hash_opaque_token(raw), UserToken.purpose == purpose.value
    )
    if lock:
        stmt = stmt.with_for_update()
    token = await session.scalar(stmt)
    if token is None:
        return TokenState.UNKNOWN, None
    if token.used_at is not None:
        return TokenState.USED, token
    if token.expires_at <= datetime.now(UTC):
        return TokenState.EXPIRED, token
    return TokenState.VALID, token
