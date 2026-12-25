import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.auth.models import RefreshToken
from app.core.config import Settings
from app.core.errors import AppError, AuthenticationError
from app.core.security import (
    burn_password_check,
    create_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from app.organizations.models import Organization
from app.users.models import User, normalize_email

INVALID_CREDENTIALS_MESSAGE = "E-mail ou senha inválidos."


class RevokeReason:
    ROTATED = "rotated"
    LOGOUT = "logout"
    REUSE_DETECTED = "reuse_detected"
    ACCOUNT_DISABLED = "account_disabled"
    PASSWORD_CHANGED = "password_changed"  # noqa: S105
    ALL_SESSIONS = "all_sessions"


@dataclass(frozen=True, slots=True)
class IssuedSession:
    user: User
    access_token: str
    access_expires_in: int
    refresh_token: str
    refresh_expires_at: datetime


def _invalid_credentials() -> AuthenticationError:
    return AuthenticationError(INVALID_CREDENTIALS_MESSAGE, code="invalid_credentials")


class EmailNotVerifiedError(AppError):
    status_code = 403
    code = "email_not_verified"
    message = "Seu e-mail ainda não foi confirmado. Use o link que enviamos ou peça um novo."


def _invalid_session() -> AuthenticationError:
    return AuthenticationError("Sessão expirada. Faça login novamente.", code="invalid_session")


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def login(self, email: str, password: str, client: ClientInfo) -> IssuedSession:
        now = datetime.now(UTC)
        normalized = normalize_email(email)
        user = await self.session.scalar(
            select(User).where(User.email == normalized).with_for_update()
        )

        if user is None:
            burn_password_check(password)
            await self._audit_login(
                None, AuditOutcome.FAILURE, client, reason="unknown_email", email=normalized
            )
            await self.session.commit()
            raise _invalid_credentials()

        password_ok = verify_password(user.password_hash, password)

        if user.locked_until is not None and user.locked_until > now:
            await self._audit_login(user, AuditOutcome.DENIED, client, reason="locked")
            await self.session.commit()
            raise _invalid_credentials()

        if not password_ok:
            user.failed_login_attempts += 1
            reason = "wrong_password"
            if user.failed_login_attempts >= self.settings.login_max_attempts:
                user.locked_until = now + timedelta(minutes=self.settings.login_lockout_minutes)
                user.failed_login_attempts = 0
                reason = "wrong_password_locked"
            await self._audit_login(user, AuditOutcome.FAILURE, client, reason=reason)
            await self.session.commit()
            raise _invalid_credentials()

        organization = await self.session.get(Organization, user.organization_id)
        if not user.is_active or organization is None or not organization.is_active:
            await self._audit_login(user, AuditOutcome.DENIED, client, reason="inactive")
            await self.session.commit()
            raise _invalid_credentials()

        # Só é revelado depois da senha correta: quem sabe a senha já sabe que a conta existe.
        if user.email_verified_at is None:
            user.failed_login_attempts = 0
            await self._audit_login(user, AuditOutcome.DENIED, client, reason="email_not_verified")
            await self.session.commit()
            raise EmailNotVerifiedError()

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)

        issued = self._issue(user, family_id=uuid.uuid4(), client=client, now=now)
        await self._audit_login(user, AuditOutcome.SUCCESS, client)
        await self.session.commit()
        return issued

    async def refresh(self, raw_token: str, client: ClientInfo) -> IssuedSession:
        now = datetime.now(UTC)
        token = await self.session.scalar(
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_opaque_token(raw_token))
            .with_for_update()
        )
        if token is None:
            raise _invalid_session()

        if token.revoked_at is not None:
            grace = timedelta(seconds=self.settings.refresh_reuse_grace_seconds)
            if token.revoked_reason == RevokeReason.ROTATED and now - token.revoked_at <= grace:
                # Renovação concorrente legítima (outra aba chegou primeiro).
                raise _invalid_session()
            if token.revoked_reason == RevokeReason.ROTATED:
                await self._revoke_family(token.family_id, RevokeReason.REUSE_DETECTED, now)
                user = await self.session.get(User, token.user_id)
                await record_event(
                    self.session,
                    action="auth.refresh_reuse",
                    outcome=AuditOutcome.DENIED,
                    organization_id=user.organization_id if user else None,
                    actor_user_id=token.user_id,
                    resource_type="session",
                    resource_id=str(token.family_id),
                    client=client,
                )
                await self.session.commit()
            raise _invalid_session()

        if token.expires_at <= now:
            raise _invalid_session()

        user = await self.session.get(User, token.user_id)
        organization = await self.session.get(Organization, user.organization_id) if user else None
        if user is None or not user.is_active or organization is None or not organization.is_active:
            await self._revoke_family(token.family_id, RevokeReason.ACCOUNT_DISABLED, now)
            await self.session.commit()
            raise _invalid_session()

        token.revoked_at = now
        token.revoked_reason = RevokeReason.ROTATED
        issued = self._issue(user, family_id=token.family_id, client=client, now=now)
        await self.session.commit()
        return issued

    async def logout(self, raw_token: str | None, client: ClientInfo) -> None:
        if not raw_token:
            return
        token = await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(raw_token))
        )
        if token is None:
            return
        await self._revoke_family(token.family_id, RevokeReason.LOGOUT, datetime.now(UTC))
        user = await self.session.get(User, token.user_id)
        await record_event(
            self.session,
            action="auth.logout",
            outcome=AuditOutcome.SUCCESS,
            organization_id=user.organization_id if user else None,
            actor_user_id=token.user_id,
            resource_type="session",
            resource_id=str(token.family_id),
            client=client,
        )
        await self.session.commit()

    def issue_session(self, user: User, client: ClientInfo) -> IssuedSession:
        """Nova sessão (nova família de refresh tokens). Quem chama faz o commit."""
        return self._issue(user, family_id=uuid.uuid4(), client=client, now=datetime.now(UTC))

    async def revoke_all_sessions(self, user: User, reason: str) -> None:
        """Encerra todas as sessões do usuário: refresh tokens e access tokens já emitidos."""
        now = datetime.now(UTC)
        user.session_version += 1
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )

    def _issue(
        self, user: User, *, family_id: uuid.UUID, client: ClientInfo, now: datetime
    ) -> IssuedSession:
        raw_refresh = generate_opaque_token()
        refresh_expires_at = now + timedelta(days=self.settings.refresh_token_ttl_days)
        self.session.add(
            RefreshToken(
                user_id=user.id,
                family_id=family_id,
                token_hash=hash_opaque_token(raw_refresh),
                expires_at=refresh_expires_at,
                ip_address=client.ip_address,
                user_agent=(client.user_agent or "")[:512] or None,
            )
        )
        access_token, expires_in = create_access_token(
            self.settings,
            user_id=user.id,
            organization_id=user.organization_id,
            session_version=user.session_version,
        )
        return IssuedSession(
            user=user,
            access_token=access_token,
            access_expires_in=expires_in,
            refresh_token=raw_refresh,
            refresh_expires_at=refresh_expires_at,
        )

    async def _revoke_family(self, family_id: uuid.UUID, reason: str, now: datetime) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )

    async def _audit_login(
        self,
        user: User | None,
        outcome: AuditOutcome,
        client: ClientInfo,
        *,
        reason: str | None = None,
        email: str | None = None,
    ) -> None:
        details: dict[str, str] = {}
        if reason:
            details["reason"] = reason
        if email:
            details["email"] = email
        await record_event(
            self.session,
            action="auth.login",
            outcome=outcome,
            organization_id=user.organization_id if user else None,
            actor_user_id=user.id if user else None,
            resource_type="user",
            resource_id=str(user.id) if user else None,
            client=client,
            details=details,
        )
