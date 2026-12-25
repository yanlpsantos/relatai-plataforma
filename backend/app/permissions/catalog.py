"""Catálogo de permissões e papéis de sistema.

As permissões são definidas em código (o código é quem as verifica) e semeadas no banco por
migração. Um teste garante que banco e código não divergem: ao adicionar uma permissão aqui,
crie também a migração que a insere.
"""

from enum import StrEnum


class Permission(StrEnum):
    ORGANIZATION_MANAGE = "organization:manage"
    USER_MANAGE = "user:manage"
    DATASOURCE_MANAGE = "datasource:manage"
    DATASOURCE_READ = "datasource:read"
    REPORT_CREATE = "report:create"
    REPORT_EDIT = "report:edit"
    REPORT_DELETE = "report:delete"
    REPORT_RUN = "report:run"
    REPORT_EXPORT = "report:export"
    SQL_ADVANCED = "sql:advanced"
    QUERY_DEBUG = "query:debug"
    COPILOT_USE = "copilot:use"
    AI_CONFIGURE = "ai:configure"
    AUDIT_READ = "audit:read"


PERMISSION_DESCRIPTIONS: dict[Permission, str] = {
    Permission.ORGANIZATION_MANAGE: "Gerenciar configurações da organização",
    Permission.USER_MANAGE: "Gerenciar usuários e papéis",
    Permission.DATASOURCE_MANAGE: "Conectar e configurar fontes de dados",
    Permission.DATASOURCE_READ: "Ver fontes de dados e campos autorizados",
    Permission.REPORT_CREATE: "Criar relatórios",
    Permission.REPORT_EDIT: "Editar relatórios",
    Permission.REPORT_DELETE: "Excluir relatórios",
    Permission.REPORT_RUN: "Executar relatórios autorizados",
    Permission.REPORT_EXPORT: "Exportar relatórios (PDF, Excel)",
    Permission.SQL_ADVANCED: "Usar o modo SQL avançado",
    Permission.QUERY_DEBUG: "Ver consultas geradas e diagnóstico",
    Permission.COPILOT_USE: "Usar o Copilot",
    Permission.AI_CONFIGURE: "Configurar provedores de IA",
    Permission.AUDIT_READ: "Consultar a trilha de auditoria",
}


class SystemRole(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    ANALYST = "analyst"
    VIEWER = "viewer"


SYSTEM_ROLES: dict[SystemRole, tuple[str, str, frozenset[Permission]]] = {
    SystemRole.ADMIN: (
        "Administrador",
        "Acesso total à organização",
        frozenset(Permission),
    ),
    SystemRole.DEVELOPER: (
        "Desenvolvedor",
        "Cria relatórios, usa SQL avançado e ferramentas de diagnóstico",
        frozenset(
            {
                Permission.DATASOURCE_READ,
                Permission.REPORT_CREATE,
                Permission.REPORT_EDIT,
                Permission.REPORT_RUN,
                Permission.REPORT_EXPORT,
                Permission.SQL_ADVANCED,
                Permission.QUERY_DEBUG,
                Permission.COPILOT_USE,
            }
        ),
    ),
    SystemRole.ANALYST: (
        "Analista",
        "Cria e exporta relatórios com os campos autorizados",
        frozenset(
            {
                Permission.DATASOURCE_READ,
                Permission.REPORT_CREATE,
                Permission.REPORT_EDIT,
                Permission.REPORT_RUN,
                Permission.REPORT_EXPORT,
                Permission.COPILOT_USE,
            }
        ),
    ),
    SystemRole.VIEWER: (
        "Visualizador",
        "Executa e exporta relatórios autorizados",
        frozenset({Permission.REPORT_RUN, Permission.REPORT_EXPORT}),
    ),
}
