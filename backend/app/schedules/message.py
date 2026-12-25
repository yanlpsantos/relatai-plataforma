"""O e-mail do agendamento: campos automáticos no assunto e no texto, e os destinatários.

Campos (entre chaves): {relatorio}, {codigo}, {data}, {hora}, {dia_da_semana}, {mes},
{mes_anterior}, {ano} e {remetente} (quem criou o agendamento) — sempre do dia e da hora do
envio, em Brasília. Um campo desconhecido é recusado ao salvar.
"""

import re
import string
from datetime import datetime, timedelta

from app.reports.parameters import TIMEZONE
from app.schedules.timing import WEEKDAYS

MONTHS = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
VARIABLES = {
    "relatorio": "nome do relatório",
    "codigo": "código do relatório (ex.: 007)",
    "data": "data do envio (ex.: 01/11/2026)",
    "hora": "hora do envio (ex.: 08:00)",
    "dia_da_semana": "dia da semana do envio",
    "mes": "mês do envio (ex.: novembro de 2026)",
    "mes_anterior": "mês anterior ao envio (ex.: outubro de 2026)",
    "ano": "ano do envio",
    "remetente": "quem criou o agendamento",
}
DEFAULT_SUBJECT = "{relatorio} — {data}"
DEFAULT_BODY = (
    "Olá,\n\nSegue em anexo o relatório “{relatorio}”, gerado em {data} às {hora}.\n\n"
    "Atenciosamente,\n{remetente}"
)
MAX_RECIPIENTS = 20
EMPTY_NOTE = "Desta vez o relatório não trouxe nenhum registro."
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def unknown_fields(text: str) -> list[str]:
    """Campos entre chaves que não existem (ou chaves mal fechadas)."""
    try:
        names = [name for _, name, _, _ in string.Formatter().parse(text) if name is not None]
    except ValueError:
        return ["{…} (chave sem fechar)"]
    return [f"{{{name}}}" for name in names if name not in VARIABLES]


def context(*, report_name: str, report_code: int, creator: str, now: datetime) -> dict[str, str]:
    local = now.astimezone(TIMEZONE)
    previous = local.replace(day=1) - timedelta(days=1)
    return {
        "relatorio": report_name,
        "codigo": f"{report_code:03d}",
        "data": local.strftime("%d/%m/%Y"),
        "hora": local.strftime("%H:%M"),
        "dia_da_semana": WEEKDAYS[local.weekday()],
        "mes": f"{MONTHS[local.month - 1]} de {local.year}",
        "mes_anterior": f"{MONTHS[previous.month - 1]} de {previous.year}",
        "ano": str(local.year),
        "remetente": creator,
    }


def fill(text: str, values: dict[str, str]) -> str:
    return text.format_map(values)


def paragraphs(text: str) -> list[list[str]]:
    """Texto → parágrafos (separados por linha em branco), cada um com as suas linhas."""
    blocks = re.split(r"\n\s*\n", text.strip())
    return [block.splitlines() for block in blocks if block.strip()]


def normalize_recipients(raw: list[str]) -> tuple[list[str], list[str]]:
    """(e-mails em minúsculas, sem repetir; os que não parecem e-mail)."""
    seen: list[str] = []
    invalid: list[str] = []
    for item in raw:
        email = item.strip().lower()
        if not email:
            continue
        if not _EMAIL.match(email) or len(email) > 320:
            invalid.append(item.strip())
        elif email not in seen:
            seen.append(email)
    return seen, invalid


def outside_domains(recipients: list[str], domains: list[str]) -> list[str]:
    """Destinatários fora dos domínios permitidos (sem domínios configurados: nenhum)."""
    if not domains:
        return []
    allowed = {d.strip().lower().lstrip("@") for d in domains}
    return [r for r in recipients if r.rsplit("@", 1)[1] not in allowed]
