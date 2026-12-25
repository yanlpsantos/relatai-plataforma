"""Cadastro público (cria organização + administrador) e confirmação de e-mail."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.auth.tokens import TokenPurpose, TokenState, find_token, issue_token
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.mail.service import enqueue_email
from app.organizations.models import Organization
from app.organizations.service import create_organization
from app.permissions.catalog import SystemRole
from app.users.models import User, normalize_email
from app.users.service import create_user, first_name, validated_email, validated_new_password


class SignupDisabledError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "signup_disabled"
    message = "O cadastro público está desabilitado. Peça um convite ao administrador."


class InvalidLinkError(AppError):
    code = "invalid_link"
    message = "Este link é inválido ou expirou. Solicite um novo."


class VerificationResult(StrEnum):
    VERIFIED = "verified"
    ALREADY_VERIFIED = "already_verified"


@dataclass(frozen=True, slots=True)
class SignupData:
    full_name: str
    email: str
    password: str
    organization_name: str


class RegistrationService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def signup(self, data: SignupData, client: ClientInfo) -> None:
        """Cria organização + admin (não confirmado) e envia o link de confirmação.

        A resposta é a mesma quando o e-mail já existe (não revelamos quem tem conta); nesse caso,
        o dono do e-mail é avisado por e-mail.
        """
        if not self.settings.signup_enabled:
            raise SignupDisabledError()

        # Validações antes de consultar o banco: o resultado não pode depender de o e-mail existir.
        email = validated_email(data.email)
        validated_new_password(data.password, email=email)

        existing = await self.session.scalar(select(User).where(User.email == email))
        if existing is not None:
            hash_password(data.password)  # custo semelhante ao do caminho de criação
            await enqueue_email(
                self.session,
                to=existing.email,
                template="account_exists",
                context={"login_link": self.settings.app_url("/login")},
                organization_id=existing.organization_id,
            )
            await record_event(
                self.session,
                action="auth.signup",
                outcome=AuditOutcome.FAILURE,
                organization_id=existing.organization_id,
                actor_user_id=None,
                resource_type="user",
                resource_id=str(existing.id),
                client=client,
                details={"reason": "email_exists"},
            )
            await self.session.commit()
            return

        organization = await create_organization(self.session, data.organization_name)
        user = await create_user(
            self.session,
            organization=organization,
            email=email,
            full_name=data.full_name,
            password=data.password,
            role_keys=[SystemRole.ADMIN.value],
        )
        await self._send_verification(user, organization, client)
        await record_event(
            self.session,
            action="auth.signup",
            outcome=AuditOutcome.SUCCESS,
            organization_id=organization.id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            client=client,
            details={"organization_created": str(organization.id)},
        )
        await self.session.commit()

    async def verify_email(
        self, raw_token: str, client: ClientInfo
    ) -> tuple[VerificationResult, str]:
        state, token = await find_token(
            self.session, raw_token, TokenPurpose.EMAIL_VERIFICATION, lock=True
        )
        user = await self.session.get(User, token.user_id) if token else None

        # Clicar duas vezes no link (ou um antivírus que abre links) não é erro.
        if state is TokenState.USED and user is not None and user.email_verified_at is not None:
            return VerificationResult.ALREADY_VERIFIED, user.email

        if (
            state is not TokenState.VALID
            or token is None
            or user is None
            or user.email != token.email
        ):
            await record_event(
                self.session,
                action="auth.email_verification",
                outcome=AuditOutcome.FAILURE,
                organization_id=user.organization_id if user else None,
                actor_user_id=user.id if user else None,
                client=client,
                details={"reason": state.value},
            )
            await self.session.commit()
            raise InvalidLinkError()

        now = datetime.now(UTC)
        token.used_at = now
        if user.email_verified_at is None:
            user.email_verified_at = now
        await record_event(
            self.session,
            action="auth.email_verification",
            outcome=AuditOutcome.SUCCESS,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            client=client,
        )
        await self.session.commit()
        return VerificationResult.VERIFIED, user.email

    async def resend_verification(self, email: str, client: ClientInfo) -> None:
        """Reenvia o link se a conta existir e não estiver confirmada (resposta sempre igual)."""
        user = await self.session.scalar(select(User).where(User.email == normalize_email(email)))
        if user is None or not user.is_active or user.email_verified_at is not None:
            return
        organization = await self.session.get(Organization, user.organization_id)
        if organization is None or not organization.is_active:
            return
        await self._send_verification(user, organization, client)
        await record_event(
            self.session,
            action="auth.verification_resent",
            outcome=AuditOutcome.SUCCESS,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            client=client,
        )
        await self.session.commit()

    async def _send_verification(
        self, user: User, organization: Organization, client: ClientInfo
    ) -> None:
        ttl_hours = self.settings.email_verification_ttl_hours
        raw = await issue_token(
            self.session,
            user=user,
            purpose=TokenPurpose.EMAIL_VERIFICATION,
            ttl=timedelta(hours=ttl_hours),
            client=client,
        )
        await enqueue_email(
            self.session,
            to=user.email,
            template="verify_email",
            context={
                "name": first_name(user.full_name),
                "organization_name": organization.name,
                # Token no fragmento (#): não vai para logs de servidores nem proxies.
                "link": self.settings.app_url(f"/verificar-email#token={raw}"),
                "valid_hours": ttl_hours,
            },
            organization_id=organization.id,
        )
