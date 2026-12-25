"""Formatação pt-BR dos valores do relatório: o mesmo texto na tela, no PDF e no Excel.

Formatos (`ReportDefinition`): `text`, `integer`, `decimal`, `currency_brl`, `percent`, `date`,
`datetime`, `time`, `cpf`, `cnpj`, `yes_no`. Sem formato escolhido, vale o padrão do tipo:

- número inteiro sem separador de milhar (costuma ser código: matrícula 10234);
- contagens e somas com separador (1.234) — ver `aggregate_format`;
- decimais e moeda com 2 casas, arredondando “para cima” no meio (0,005 → 0,01);
- datas DD/MM/AAAA; sim/não como “Sim”/“Não”; vazio em branco.

Percentual: o número já está em “por cento” (15,3 → “15,3%”), como nos sistemas de RH.
"""

import re
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

PLAIN = "plain"  # padrão interno para inteiros: sem separador de milhar

DEFAULT_FORMATS = {
    "text": "text",
    "integer": PLAIN,
    "decimal": "decimal",
    "date": "date",
    "datetime": "datetime",
    "time": "time",
    "boolean": "yes_no",
}
NUMERIC_FORMATS = {PLAIN, "integer", "decimal", "currency_brl", "percent"}


def default_format(kind: str | None) -> str:
    return DEFAULT_FORMATS.get(kind or "", "text")


def aggregate_format(fn: str, kind: str | None) -> str:
    """Contagem e soma de inteiros com separador de milhar; média sempre decimal."""
    if fn in {"count", "count_distinct"}:
        return "integer"
    if fn == "avg":
        return "decimal"
    if kind == "integer":
        return "integer"
    return default_format(kind)


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float | str):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    return None


def _grouped(number: Decimal, places: int) -> str:
    """1234567.891 → “1.234.567,89” (arredondando meio para cima)."""
    quantum = Decimal(1).scaleb(-places)
    rounded = number.quantize(quantum, rounding=ROUND_HALF_UP)
    sign = "-" if rounded < 0 else ""
    text = f"{abs(rounded):,.{places}f}"  # 1,234,567.89
    return sign + text.replace(",", "_").replace(".", ",").replace("_", ".")


def _digits(value: Any, size: int) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        digits = str(value)
    elif isinstance(value, Decimal) and value == value.to_integral_value():
        digits = str(int(value))
    elif isinstance(value, str):
        # Só dígitos e a pontuação de documento; qualquer outra coisa sai como veio.
        if not re.fullmatch(r"[\d.\-/ ]*\d[\d.\-/ ]*", value):
            return None
        digits = re.sub(r"\D", "", value)
    else:
        return None
    digits = digits.zfill(size)
    return digits if len(digits) == size else None


def format_value(value: Any, fmt: str | None, kind: str | None = None) -> str:
    """Texto do valor no formato pedido (ou no padrão do tipo). Nunca falha: na dúvida, `str`."""
    if value is None:
        return ""
    fmt = fmt or default_format(kind)
    if fmt in NUMERIC_FORMATS:
        number = _decimal(value)
        if number is None:
            return str(value)
        if fmt == PLAIN:
            return str(int(number)) if number == number.to_integral_value() else _grouped(number, 2)
        if fmt == "integer":
            return _grouped(number, 0)
        if fmt == "decimal":
            return _grouped(number, 2)
        if fmt == "currency_brl":
            text = _grouped(number, 2)
            return f"-R$ {text[1:]}" if text.startswith("-") else f"R$ {text}"
        # percent: até 2 casas, sem zeros sobrando (15,30 → 15,3; 15,00 → 15)
        text = _grouped(number, 2)
        if "," in text:
            text = text.rstrip("0").rstrip(",")
        return f"{text}%"
    if fmt == "date" and isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if fmt == "datetime" and isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M")
    if fmt == "datetime" and isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if fmt == "time" and isinstance(value, datetime | time):
        return value.strftime("%H:%M")
    if fmt == "yes_no":
        if isinstance(value, bool) or value in (0, 1):
            return "Sim" if value else "Não"
        return str(value)
    if fmt == "cpf":
        digits = _digits(value, 11)
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}" if digits else str(value)
    if fmt == "cnpj":
        digits = _digits(value, 14)
        if not digits:
            return str(value)
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    if isinstance(value, Decimal):
        return format_value(value, "decimal")
    if isinstance(value, datetime):
        return format_value(value, "datetime")
    if isinstance(value, date):
        return format_value(value, "date")
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    return str(value)
