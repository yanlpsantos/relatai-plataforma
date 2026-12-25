"""row level security

Isolamento entre organizações também no PostgreSQL (ver app/db/tenancy.py).

- Papel `relatai_app` (sem login, sem posse das tabelas, sem BYPASSRLS): a aplicação roda com ele
  (`SET ROLE`, ver `RELATAI_DATABASE_ROLE`). Só DML; a auditoria só recebe e lê (nem o dono da
  linha apaga ou altera); `permissions` e `alembic_version` só leitura. Tabelas criadas por
  migrações futuras já nascem com as mesmas permissões (default privileges).
- RLS em toda tabela com `organization_id`, e nas que dependem de usuário ou papel (pela linha do
  usuário/papel, que já tem a política). `relatai_visible(org)` decide: escopo de sistema vê
  tudo; escopo de organização, só a dela; sem escopo, nada.
- O dono (quem roda as migrações) não é afetado. O papel é do servidor inteiro: o downgrade
  não o apaga (outros bancos do mesmo servidor, como o de testes, usam o mesmo).

Revision ID: 0022
Revises: 0021
Create Date: 2026-10-07 15:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "relatai_app"

# organization_id obrigatório.
TENANT_TABLES = (
    "catalog_columns",
    "catalog_discoveries",
    "catalog_foreign_keys",
    "catalog_relationships",
    "catalog_tables",
    "company_logos",
    "copilot_conversations",
    "copilot_messages",
    "copilot_proposals",
    "data_sources",
    "images",
    "report_categories",
    "report_versions",
    "reports",
    "users",
)
# organization_id opcional: sem organização, só o escopo de sistema vê.
OPTIONAL_TENANT_TABLES = ("audit_logs", "email_outbox")
# Dependem de outra tabela protegida (a linha só aparece se a dona aparecer).
CHILD_TABLES = {
    "refresh_tokens": "EXISTS (SELECT 1 FROM users u WHERE u.id = user_id)",
    "user_tokens": "EXISTS (SELECT 1 FROM users u WHERE u.id = user_id)",
    "user_roles": "EXISTS (SELECT 1 FROM users u WHERE u.id = user_id)",
    "role_permissions": "EXISTS (SELECT 1 FROM roles r WHERE r.id = role_id)",
}
ALL_PROTECTED = (
    *TENANT_TABLES,
    *OPTIONAL_TENANT_TABLES,
    *CHILD_TABLES,
    "roles",
    "organizations",
)


def _policy(table: str, using: str, check: str | None = None) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} USING ({using}) WITH CHECK ({check or using})"
    )


def upgrade() -> None:
    op.execute(
        f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} NOLOGIN NOBYPASSRLS;
            END IF;
        END $$
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"REVOKE INSERT, UPDATE, DELETE ON alembic_version, permissions FROM {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON audit_logs FROM {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}"
    )

    op.execute(
        """
        CREATE FUNCTION relatai_visible(org uuid) RETURNS boolean
        LANGUAGE sql STABLE AS $$
            SELECT coalesce(current_setting('relatai.system', true), '') = 'on'
                OR org = nullif(current_setting('relatai.organization_id', true), '')::uuid
        $$
        """
    )
    for table in (*TENANT_TABLES, *OPTIONAL_TENANT_TABLES):
        _policy(table, "relatai_visible(organization_id)")
    # Papéis de sistema (sem organização) aparecem para todos; só a própria organização cria.
    _policy(
        "roles",
        "organization_id IS NULL OR relatai_visible(organization_id)",
        "relatai_visible(organization_id)",
    )
    _policy("organizations", "relatai_visible(id)")
    for table, using in CHILD_TABLES.items():
        _policy(table, using)


def downgrade() -> None:
    for table in ALL_PROTECTED:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION relatai_visible(uuid)")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM relatai_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {APP_ROLE}"
    )
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
