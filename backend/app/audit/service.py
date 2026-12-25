import uuid
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import ActorType, AuditLog, AuditOutcome
from app.core.logging import get_logger

audit_log = get_logger("audit")


@dataclass(frozen=True, slots=True)
class ClientInfo:
    ip_address: str | None = None
    user_agent: str | None = None


async def record_event(
    session: AsyncSession,
    *,
    action: str,
    outcome: AuditOutcome,
    organization_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    actor_type: ActorType = ActorType.USER,
    resource_type: str | None = None,
    resource_id: str | None = None,
    client: ClientInfo | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Adiciona um evento à sessão. Quem chama controla o commit (mesma transação da ação).

    Nunca passe senhas, tokens ou valores de dados em `details`.
    """
    client = client or ClientInfo()
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    entry = AuditLog(
        organization_id=organization_id,
        actor_type=actor_type.value,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome.value,
        ip_address=client.ip_address,
        user_agent=(client.user_agent or "")[:512] or None,
        request_id=request_id,
        details=details or {},
    )
    session.add(entry)
    audit_log.info(
        action,
        outcome=outcome.value,
        organization_id=str(organization_id) if organization_id else None,
        actor_user_id=str(actor_user_id) if actor_user_id else None,
        actor_type=actor_type.value,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details or {},
    )
    return entry
