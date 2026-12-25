"""Renderização dos e-mails (pt-BR) a partir de templates Jinja2 com autoescape no HTML."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

_TEMPLATES_DIR = Path(__file__).parent / "templates"

SUBJECTS: dict[str, str] = {
    "verify_email": "Confirme seu e-mail no RelatAI",
    "account_exists": "Tentativa de cadastro com o seu e-mail",
    "password_reset": "Redefinição de senha do RelatAI",
    "password_changed": "Sua senha do RelatAI foi alterada",
    "invitation": "Seu convite para o RelatAI",
    # O assunto vem do agendamento (`subject=` em `render_email`).
    "scheduled_report": "Relatório do RelatAI",
    "schedule_failed": "Um envio agendado do RelatAI não deu certo",
}

_env = Environment(
    loader=FileSystemLoader(_TEMPLATES_DIR),
    autoescape=select_autoescape(enabled_extensions=("html",), default_for_string=False),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


def render_email(
    template: str, context: dict[str, Any], *, subject: str | None = None
) -> RenderedEmail:
    """`subject`: assunto próprio (ex.: o escrito no agendamento) no lugar do padrão."""
    if template not in SUBJECTS:
        raise ValueError(f"Template de e-mail desconhecido: {template}")
    title = subject or SUBJECTS[template]
    return RenderedEmail(
        subject=title,
        text=_env.get_template(f"{template}.txt").render(**context),
        html=_env.get_template(f"{template}.html").render(subject=title, **context),
    )
