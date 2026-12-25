"""schedule emails

O envio por e-mail dos agendamentos.

- `report_schedules`: destinatários, assunto, texto e o que fazer quando o relatório vem vazio.
- `organizations.email_domains`: domínios para onde os relatórios podem ir (vazio = qualquer).
- `email_outbox.recipients`: vários destinatários num e-mail só; `email_attachments`: os
  arquivos anexos, apagados assim que o envio termina (como o corpo). RLS pela linha do e-mail.

Revision ID: 0025
Revises: 0024
Create Date: 2026-10-08 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("email_domains", postgresql.JSONB(), server_default="[]", nullable=False),
    )
    op.add_column(
        "report_schedules",
        sa.Column("recipients", postgresql.JSONB(), server_default="[]", nullable=False),
    )
    op.add_column(
        "report_schedules", sa.Column("subject", sa.String(200), server_default="", nullable=False)
    )
    op.add_column(
        "report_schedules", sa.Column("body", sa.Text(), server_default="", nullable=False)
    )
    op.add_column(
        "report_schedules",
        sa.Column("empty_behavior", sa.String(8), server_default="send", nullable=False),
    )
    op.add_column("email_outbox", sa.Column("recipients", postgresql.JSONB()))
    op.create_table(
        "email_attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "outbox_id",
            sa.Uuid(),
            sa.ForeignKey("email_outbox.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
    )
    op.execute("ALTER TABLE email_attachments ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON email_attachments "
        "USING (EXISTS (SELECT 1 FROM email_outbox o WHERE o.id = outbox_id)) "
        "WITH CHECK (EXISTS (SELECT 1 FROM email_outbox o WHERE o.id = outbox_id))"
    )


def downgrade() -> None:
    op.drop_table("email_attachments")
    op.drop_column("email_outbox", "recipients")
    op.drop_column("report_schedules", "empty_behavior")
    op.drop_column("report_schedules", "body")
    op.drop_column("report_schedules", "subject")
    op.drop_column("report_schedules", "recipients")
    op.drop_column("organizations", "email_domains")
