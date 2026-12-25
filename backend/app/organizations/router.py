"""Configurações da empresa (os domínios de e-mail ficam na tela de Agendamentos)."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from app.api.deps import (
    Client,
    DbSession,
    Principal,
    require_permission,
)
from app.audit.models import AuditOutcome
from app.audit.service import record_event
from app.permissions.catalog import Permission

router = APIRouter(prefix="/organization", tags=["organization"])

Manager = Annotated[Principal, Depends(require_permission(Permission.ORGANIZATION_MANAGE))]
_DOMAIN = r"^(?=.{3,253}$)([a-z0-9-]+\.)+[a-z]{2,}$"


class EmailDomains(BaseModel):
    """Domínios para onde os relatórios agendados podem ir; vazio = qualquer e-mail."""

    domains: list[str] = Field(default=[], max_length=20)

    @field_validator("domains")
    @classmethod
    def _clean(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            domain = item.strip().lower().lstrip("@")
            if not domain:
                continue
            if not re.match(_DOMAIN, domain):
                raise ValueError(f"“{item.strip()}” não é um domínio (ex.: empresa.com.br).")
            if domain not in cleaned:
                cleaned.append(domain)
        return cleaned


@router.get("/email-domains", response_model=EmailDomains)
async def get_email_domains(principal: Manager) -> EmailDomains:
    return EmailDomains(domains=principal.organization.email_domains)


@router.put("/email-domains", response_model=EmailDomains)
async def set_email_domains(
    body: EmailDomains, principal: Manager, session: DbSession, client: Client
) -> EmailDomains:
    organization = principal.organization  # carregada nesta mesma sessão
    before = list(organization.email_domains)
    organization.email_domains = body.domains
    await record_event(
        session,
        action="organization.email_domains_changed",
        outcome=AuditOutcome.SUCCESS,
        organization_id=organization.id,
        actor_user_id=principal.user.id,
        resource_type="organization",
        resource_id=str(organization.id),
        client=client,
        details={"before": before, "after": body.domains},
    )
    await session.commit()
    return EmailDomains(domains=organization.email_domains)
