"""Importa todos os modelos para registrá-los em `Base.metadata` (Alembic e testes).

Ao criar um módulo com modelos novos, importe-o aqui.
"""

from app.audit.models import AuditLog
from app.auth.models import RefreshToken, UserToken
from app.catalog.models import (
    CatalogColumn,
    CatalogDiscovery,
    CatalogForeignKey,
    CatalogRelationship,
    CatalogStudy,
    CatalogSuggestion,
    CatalogTable,
)
from app.copilot.models import CopilotConversation, CopilotMessage, CopilotProposal
from app.core.rate_limit import RateLimitBucket
from app.datasources.models import DataSource
from app.db.base import Base
from app.images.models import DatabaseLogo, OrganizationImage
from app.jobs.models import Job, WorkerHeartbeat
from app.mail.models import EmailAttachment, EmailOutbox
from app.organizations.models import Organization
from app.permissions.models import PermissionRecord, Role, RolePermission, UserRole
from app.reports.models import Report, ReportCategory, ReportVersion
from app.schedules.models import ReportSchedule
from app.users.models import User

__all__ = [
    "AuditLog",
    "Base",
    "CatalogColumn",
    "CatalogDiscovery",
    "CatalogForeignKey",
    "CatalogRelationship",
    "CatalogStudy",
    "CatalogSuggestion",
    "CatalogTable",
    "CopilotConversation",
    "CopilotMessage",
    "CopilotProposal",
    "DataSource",
    "DatabaseLogo",
    "EmailAttachment",
    "EmailOutbox",
    "Job",
    "Organization",
    "OrganizationImage",
    "PermissionRecord",
    "RateLimitBucket",
    "RefreshToken",
    "Report",
    "ReportCategory",
    "ReportSchedule",
    "ReportVersion",
    "Role",
    "RolePermission",
    "User",
    "UserRole",
    "UserToken",
    "WorkerHeartbeat",
]
