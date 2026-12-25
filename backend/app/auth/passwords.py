"""Senha esquecida, redefinição por link, troca de senha e encerramento de sessões."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.auth.registration import InvalidLinkError
from app.auth.service import AuthService, IssuedSession, RevokeReason
from app.auth.tokens import TokenPurpose, TokenState, find_token, issue_token
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import hash_password, verify_password
from app.mail.service import enqueue_email
from app.organizations.models import Organization
from app.users.models import User, normalize_email
from app.users.service import first_name, validated_new_password

BRASILIA = ZoneInfo("America/Sao_Paulo")


class InvalidCurrentPasswordError(AppError):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "invalid_current_password"
    message = "A senha atual está incorreta."


class SamePasswordError(AppError):
    code = "same_password"
    message = "A nova senha precisa ser diferente da atual."


class PasswordService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def request_reset(self, email: str, client: ClientInfo) -> None:
        """Envia o link de redefinição se a conta existir e estiver ativa (resposta igual)."""
        user = await self.session.scalar(select(User).where(User.email == normalize_email(email)))
        if user is None or not user.is_active:
            return
        organization = await self.session.get(Organization, user.organization_id)
        if organization is None or not organization.is_active:
            return

        ttl = self.settings.password_reset_ttl_minutes
        raw = await issue_token(
            self.session,
            user=user,
            purpose=TokenPurpose.PASSWORD_RESET,
            ttl=timedelta(minutes=ttl),
            client=client,
        )
        await enqueue_email(
            self.session,
            to=user.email,
            template="password_reset",
            context={
                "name": first_name(user.full_name),
                "link": self.settings.app_url(f"/redefinir-senha#token={raw}"),
                "valid_minutes": ttl,
            },
            organization_id=user.organization_id,
        )
        await self._audit(user, "auth.password_reset_requested", AuditOutcome.SUCCESS, client)
        await self.session.commit()

    async def check_reset_token(self, raw_token: str) -> str:
        """Valida o link sem consumi-lo (a tela mostra "link expirado" antes do formulário)."""
        state, token = await find_token(self.session, raw_token, TokenPurpose.PASSWORD_RESET)
        if state is not TokenState.VALID or token is None:
            raise InvalidLinkError()
        return token.email

    async def reset_password(self, raw_token: str, new_password: str, client: ClientInfo) -> str:
        state, token = await find_token(
            self.session, raw_token, TokenPurpose.PASSWORD_RESET, lock=True
        )
        user = await self.session.get(User, token.user_id) if token else None
        if (
            state is not TokenState.VALID
            or token is None
            or user is None
            or not user.is_active
            or user.email != token.email
        ):
            if user is not None:
                await self._audit(
                    user, "auth.password_reset", AuditOutcome.FAILURE, client, reason=state.value
                )
                await self.session.commit()
            raise InvalidLinkError()

        # Validar antes de consumir: senha fraca não gasta o link.
        validated_new_password(new_password, email=user.email)

        now = datetime.now(UTC)
        token.used_at = now
        user.password_hash = hash_password(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        if user.email_verified_at is None:
            user.email_verified_at = now  # o link provou a posse do e-mail
        await AuthService(self.session, self.settings).revoke_all_sessions(
            user, RevokeReason.PASSWORD_CHANGED
        )
        await self._notify_changed(user, now)
        await self._audit(user, "auth.password_reset", AuditOutcome.SUCCESS, client)
        await self.session.commit()
        return user.email

    async def change_password(
        self, user: User, current_password: str, new_password: str, client: ClientInfo
    ) -> IssuedSession:
        """Troca a senha, encerra todas as sessões e abre uma nova para quem fez a troca."""
        if not verify_password(user.password_hash, current_password):
            await self._audit(
                user, "auth.password_changed", AuditOutcome.FAILURE, client, reason="wrong_current"
            )
            await self.session.commit()
            raise InvalidCurrentPasswordError()
        if verify_password(user.password_hash, new_password):
            raise SamePasswordError()
        validated_new_password(new_password, email=user.email)

        now = datetime.now(UTC)
        user.password_hash = hash_password(new_password)
        auth = AuthService(self.session, self.settings)
        await auth.revoke_all_sessions(user, RevokeReason.PASSWORD_CHANGED)
        issued = auth.issue_session(user, client)
        await self._notify_changed(user, now)
        await self._audit(user, "auth.password_changed", AuditOutcome.SUCCESS, client)
        await self.session.commit()
        return issued

    async def revoke_all_sessions(self, user: User, client: ClientInfo) -> None:
        await AuthService(self.session, self.settings).revoke_all_sessions(
            user, RevokeReason.ALL_SESSIONS
        )
        await self._audit(user, "auth.sessions_revoked", AuditOutcome.SUCCESS, client)
        await self.session.commit()

    async def _notify_changed(self, user: User, when: datetime) -> None:
        await enqueue_email(
            self.session,
            to=user.email,
            template="password_changed",
            context={
                "name": first_name(user.full_name),
                "changed_at": when.astimezone(BRASILIA).strftime("%d/%m/%Y às %H:%M"),
                "reset_link": self.settings.app_url("/esqueci-senha"),
            },
            organization_id=user.organization_id,
        )

    async def _audit(
        self,
        user: User,
        action: str,
        outcome: AuditOutcome,
        client: ClientInfo,
        *,
        reason: str | None = None,
    ) -> None:
        await record_event(
            self.session,
            action=action,
            outcome=outcome,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            client=client,
            details={"reason": reason} if reason else None,
        )
