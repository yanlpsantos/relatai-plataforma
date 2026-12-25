"""Pessoas da organização: convidar, trocar o papel, desativar e reativar.

- **Convite**: o administrador informa nome, e-mail e papel. O usuário nasce sem senha utilizável e
  com o e-mail não confirmado; o link do e-mail (válido por `RELATAI_INVITATION_TTL_DAYS`) define a
  senha e confirma o e-mail. Reenviar troca o link; cancelar apaga a conta que nunca foi usada.
- **Um papel por pessoa** na tela: trocar o papel substitui os que ela tinha.
- **Sempre sobra um administrador ativo**: ninguém tira o papel nem desativa o último. Ninguém
  muda o próprio papel nem se desativa (outro administrador faz isso).
- Desativar encerra na hora todas as sessões da pessoa. Tudo vai para a auditoria.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditOutcome
from app.audit.service import ClientInfo, record_event
from app.auth.models import UserToken
from app.auth.registration import InvalidLinkError
from app.auth.service import AuthService, RevokeReason
from app.auth.tokens import TokenPurpose, TokenState, find_token, issue_token
from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.security import generate_opaque_token, hash_password
from app.db.base import ALPHABETICAL
from app.db.tenancy import elevated
from app.mail.service import enqueue_email
from app.organizations.models import Organization
from app.permissions.catalog import SystemRole
from app.permissions.models import Role, UserRole
from app.permissions.service import assign_role
from app.users.models import User
from app.users.service import first_name, validated_email, validated_new_password

UserStatus = Literal["active", "invited", "invite_expired", "inactive"]


class LastAdminError(ConflictError):
    code = "last_admin"
    message = "A empresa precisa de pelo menos um administrador ativo."


class SelfChangeError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "self_change"


class NotInvitedError(ConflictError):
    code = "not_invited"
    message = "Esta pessoa já aceitou o convite."


@dataclass(frozen=True, slots=True)
class RoleOption:
    key: str
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class Member:
    user: User
    roles: list[RoleOption]
    status: UserStatus
    invite_expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class Invitation:
    email: str
    full_name: str
    organization_name: str


def _is_pending(user: User) -> bool:
    return user.invited_at is not None and user.email_verified_at is None


class UserAdminService:
    def __init__(
        self, session: AsyncSession, settings: Settings, actor: User, client: ClientInfo
    ) -> None:
        self.session = session
        self.settings = settings
        self.actor = actor
        self.organization_id = actor.organization_id
        self.client = client

    # --- Consultas ----------------------------------------------------------------------------

    async def roles(self) -> list[RoleOption]:
        """Papéis que podem ser dados: os de sistema e os da organização."""
        rows = await self.session.scalars(
            select(Role)
            .where(
                or_(Role.organization_id.is_(None), Role.organization_id == self.organization_id)
            )
            .order_by(Role.is_system.desc(), Role.name)
        )
        options = [RoleOption(r.key, r.name, r.description) for r in rows]
        # Do mais amplo ao mais restrito (o mesmo de SystemRole), depois os da organização.
        order = {role.value: index for index, role in enumerate(SystemRole)}
        return sorted(options, key=lambda r: order.get(r.key, len(order)))

    async def members(self) -> list[Member]:
        users = list(
            await self.session.scalars(
                select(User)
                .where(User.organization_id == self.organization_id)
                .order_by(User.full_name.collate(ALPHABETICAL), User.email)
            )
        )
        ids = [u.id for u in users]
        roles: dict[uuid.UUID, list[RoleOption]] = {i: [] for i in ids}
        expires: dict[uuid.UUID, datetime] = {}
        if ids:
            for user_id, role in await self.session.execute(
                select(UserRole.user_id, Role)
                .join(Role, Role.id == UserRole.role_id)
                .where(
                    UserRole.user_id.in_(ids),
                    or_(
                        Role.organization_id.is_(None),
                        Role.organization_id == self.organization_id,
                    ),
                )
                .order_by(Role.name)
            ):
                roles[user_id].append(RoleOption(role.key, role.name, role.description))
            for user_id, last in await self.session.execute(
                select(UserToken.user_id, func.max(UserToken.expires_at))
                .where(
                    UserToken.user_id.in_(ids),
                    UserToken.purpose == TokenPurpose.INVITATION.value,
                    UserToken.used_at.is_(None),
                )
                .group_by(UserToken.user_id)
            ):
                expires[user_id] = last
        now = datetime.now(UTC)
        members = []
        for user in users:
            status_: UserStatus = "active"
            if not user.is_active:
                status_ = "inactive"
            elif _is_pending(user):
                expiry = expires.get(user.id)
                status_ = "invited" if expiry is not None and expiry > now else "invite_expired"
            pending = status_ in ("invited", "invite_expired")
            members.append(
                Member(user, roles[user.id], status_, expires.get(user.id) if pending else None)
            )
        return members

    async def member(self, user_id: uuid.UUID) -> Member:
        found = next((m for m in await self.members() if m.user.id == user_id), None)
        if found is None:
            raise NotFoundError("Pessoa não encontrada.")
        return found

    async def _user(self, user_id: uuid.UUID, *, lock: bool = False) -> User:
        stmt = select(User).where(User.id == user_id, User.organization_id == self.organization_id)
        if lock:
            stmt = stmt.with_for_update()
        user = await self.session.scalar(stmt)
        if user is None:
            raise NotFoundError("Pessoa não encontrada.")
        return user

    async def _role(self, key: str) -> Role:
        role = await self.session.scalar(
            select(Role)
            .where(
                Role.key == key,
                or_(Role.organization_id.is_(None), Role.organization_id == self.organization_id),
            )
            .order_by(Role.organization_id.is_(None))
            .limit(1)
        )
        if role is None:
            raise NotFoundError("Papel não encontrado.", code="role_not_found")
        return role

    async def _active_admins(self) -> set[uuid.UUID]:
        """Quem tem o papel de administrador e está ativo (com o e-mail confirmado)."""
        admin = await self._role(SystemRole.ADMIN.value)
        rows = await self.session.scalars(
            select(User.id)
            .join(UserRole, UserRole.user_id == User.id)
            .where(
                UserRole.role_id == admin.id,
                User.organization_id == self.organization_id,
                User.is_active.is_(True),
                User.email_verified_at.is_not(None),
            )
            .with_for_update(of=User)
        )
        return set(rows)

    # --- Convites -----------------------------------------------------------------------------

    async def invite(self, full_name: str, email: str, role_key: str) -> User:
        normalized = validated_email(email)
        role = await self._role(role_key)
        with elevated(self.session):  # o e-mail é único entre todas as organizações
            taken = await self.session.scalar(select(User.id).where(User.email == normalized))
        if taken:
            raise ConflictError("Este e-mail já tem uma conta no RelatAI.", code="email_taken")
        user = User(
            organization_id=self.organization_id,
            email=normalized,
            full_name=" ".join(full_name.split()),
            # Senha impossível de adivinhar e que ninguém conhece: só o convite define a de verdade.
            password_hash=hash_password(generate_opaque_token()),
            invited_at=datetime.now(UTC),
            invited_by=self.actor.id,
        )
        self.session.add(user)
        await self.session.flush()
        self.session.add(UserRole(user_id=user.id, role_id=role.id, granted_by=self.actor.id))
        await self._send_invitation(user)
        await self._audit("user.invited", user, {"role": role.key})
        await self.session.commit()
        return user

    async def resend(self, user_id: uuid.UUID) -> User:
        user = await self._user(user_id, lock=True)
        if not _is_pending(user):
            raise NotInvitedError()
        if not user.is_active:
            raise ConflictError("Reative a pessoa antes de reenviar o convite.", code="inactive")
        await self._send_invitation(user)
        await self._audit("user.invitation_resent", user)
        await self.session.commit()
        return user

    async def cancel(self, user_id: uuid.UUID) -> None:
        """Apaga a conta de um convite não aceito (ex.: e-mail digitado errado)."""
        user = await self._user(user_id, lock=True)
        if not _is_pending(user):
            raise NotInvitedError()
        await self._audit("user.invitation_canceled", user, {"email": user.email})
        await self.session.execute(delete(User).where(User.id == user.id))
        await self.session.commit()

    async def _send_invitation(self, user: User) -> None:
        days = self.settings.invitation_ttl_days
        raw = await issue_token(
            self.session,
            user=user,
            purpose=TokenPurpose.INVITATION,
            ttl=timedelta(days=days),
            client=self.client,
        )
        organization = await self.session.get(Organization, self.organization_id)
        await enqueue_email(
            self.session,
            to=user.email,
            template="invitation",
            context={
                "name": first_name(user.full_name),
                "inviter": self.actor.full_name,
                "organization": organization.name if organization else "",
                "link": self.settings.app_url(f"/convite#token={raw}"),
                "valid_days": days,
            },
            organization_id=self.organization_id,
        )

    # --- Papel e situação ---------------------------------------------------------------------

    async def change_role(self, user_id: uuid.UUID, role_key: str) -> None:
        user = await self._user(user_id, lock=True)
        if user.id == self.actor.id:
            raise SelfChangeError(
                "Você não pode mudar o próprio papel. Peça a outro administrador."
            )
        role = await self._role(role_key)
        admins = await self._active_admins()
        if user.id in admins and role.key != SystemRole.ADMIN.value and admins == {user.id}:
            raise LastAdminError()
        current = await self.session.scalars(
            select(Role.key)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id)
        )
        before = sorted(current)
        await self.session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        await self.session.flush()
        await assign_role(self.session, user=user, role_key=role.key, granted_by=self.actor.id)
        await self._audit("user.role_changed", user, {"before": before, "after": [role.key]})
        await self.session.commit()

    async def deactivate(self, user_id: uuid.UUID) -> None:
        user = await self._user(user_id, lock=True)
        if user.id == self.actor.id:
            raise SelfChangeError("Você não pode desativar a própria conta.")
        if not user.is_active:
            return
        if await self._active_admins() == {user.id}:
            raise LastAdminError()
        user.is_active = False
        await AuthService(self.session, self.settings).revoke_all_sessions(
            user, RevokeReason.ACCOUNT_DISABLED
        )
        await self._audit("user.deactivated", user)
        await self.session.commit()

    async def activate(self, user_id: uuid.UUID) -> None:
        user = await self._user(user_id, lock=True)
        if user.is_active:
            return
        user.is_active = True
        user.failed_login_attempts = 0
        user.locked_until = None
        await self._audit("user.activated", user)
        await self.session.commit()

    async def _audit(
        self, action: str, user: User, details: dict[str, object] | None = None
    ) -> None:
        await record_event(
            self.session,
            action=action,
            outcome=AuditOutcome.SUCCESS,
            organization_id=self.organization_id,
            actor_user_id=self.actor.id,
            resource_type="user",
            resource_id=str(user.id),
            client=self.client,
            details=details,
        )


# --- Aceitar o convite (sem login) ---------------------------------------------------------------


class InvitationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _valid(self, raw_token: str, *, lock: bool = False) -> tuple[UserToken, User]:
        state, token = await find_token(self.session, raw_token, TokenPurpose.INVITATION, lock=lock)
        user = await self.session.get(User, token.user_id) if token else None
        organization = await self.session.get(Organization, user.organization_id) if user else None
        if (
            state is not TokenState.VALID
            or token is None
            or user is None
            or not user.is_active
            or user.email != token.email
            or not _is_pending(user)
            or organization is None
            or not organization.is_active
        ):
            raise InvalidLinkError("Este convite não vale mais. Peça um novo a quem convidou você.")
        return token, user

    async def check(self, raw_token: str) -> Invitation:
        """Confere o link sem usá-lo (a tela mostra o convite antes do formulário)."""
        _, user = await self._valid(raw_token)
        organization = await self.session.get(Organization, user.organization_id)
        return Invitation(user.email, user.full_name, organization.name if organization else "")

    async def accept(self, raw_token: str, new_password: str, client: ClientInfo) -> str:
        token, user = await self._valid(raw_token, lock=True)
        # Senha fraca não gasta o convite.
        validated_new_password(new_password, email=user.email)
        now = datetime.now(UTC)
        token.used_at = now
        user.password_hash = hash_password(new_password)
        user.email_verified_at = now  # o link provou a posse do e-mail
        await record_event(
            self.session,
            action="user.invitation_accepted",
            outcome=AuditOutcome.SUCCESS,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            client=client,
        )
        await self.session.commit()
        return user.email
