"""Respostas às perguntas do relatório (parâmetros): conferir, converter e completar.

Recebe o que a pessoa, a tela ou o Copilot informou (JSON) e devolve os valores prontos para o
motor de consultas — ou a lista de problemas, todos de uma vez, cada um apontando a pergunta.

- Formatos da API: datas `AAAA-MM-DD`, data e hora `AAAA-MM-DDTHH:MM[:SS]`, hora `HH:MM`,
  números com ponto (`1234.56`). O formato brasileiro fica com a tela, que converte.
- Em branco (ausente, `null`, `""` ou `[]`): vale o padrão; sem padrão, obrigatório é erro e
  opcional fica sem valor (a condição que o usa é ignorada).
- "Hoje" e os padrões relativos seguem o horário de Brasília.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from app.reports.definition import (
    MAX_LIST_VALUES,
    Condition,
    FilterGroup,
    Parameter,
    RelativeDate,
    ReportDefinition,
    relative_date,
)
from app.reports.validation import Issue

TIMEZONE = ZoneInfo("America/Sao_Paulo")
_DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")


def local_today(now: datetime | None = None) -> date:
    return (now or datetime.now(TIMEZONE)).astimezone(TIMEZONE).date()


def _blank(value: Any) -> bool:
    return value is None or value == "" or value == []


def _convert(kind: str, value: Any) -> tuple[Any, str | None]:
    """(valor convertido, problema). O problema completa a frase “O valor “x” …”."""
    if kind == "text":
        if not isinstance(value, str):
            return None, "precisa ser um texto"
        return (value, None) if len(value) <= 1000 else (None, "pode ter no máximo 1000 caracteres")
    if kind == "integer":
        if isinstance(value, int) and not isinstance(value, bool):
            return value, None
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            return int(value), None
        return None, "precisa ser um número inteiro"
    if kind == "decimal":
        if isinstance(value, int | float) and not isinstance(value, bool):
            return Decimal(str(value)), None
        if isinstance(value, str) and _DECIMAL.match(value.strip()):
            try:
                return Decimal(value.strip()), None
            except InvalidOperation:
                pass
        return None, "precisa ser um número (com ponto nas casas decimais, ex.: 1234.56)"
    if kind == "boolean":
        return (value, None) if isinstance(value, bool) else (None, "precisa ser sim ou não")
    parsers: dict[str, tuple[Any, str]] = {
        "date": (date.fromisoformat, "uma data válida (AAAA-MM-DD)"),
        "datetime": (datetime.fromisoformat, "uma data e hora válida (AAAA-MM-DDTHH:MM)"),
        "time": (time.fromisoformat, "uma hora válida (HH:MM)"),
    }
    parse, expected = parsers[kind]
    if isinstance(value, str):
        try:
            parsed = parse(value.strip())
        except ValueError:
            pass
        else:
            if isinstance(parsed, datetime) and parsed.tzinfo is not None:
                parsed = parsed.astimezone(TIMEZONE).replace(tzinfo=None)
            if kind == "date" and isinstance(parsed, datetime):
                return None, f"precisa ser {expected}"
            return parsed, None
    return None, f"precisa ser {expected}"


def default_value(parameter: Parameter, today: date) -> Any:
    """Padrão já convertido (relativo calculado para `today`), ou None."""
    default = parameter.default
    if default is None:
        return None
    if isinstance(default, RelativeDate):
        day = relative_date(default.relative, today, default.days)
        if parameter.type == "datetime":
            # Fins de período vão até o último segundo do dia.
            end = default.relative.endswith("_end")
            return datetime.combine(day, time(23, 59, 59) if end else time(0, 0))
        return day
    items = default if isinstance(default, list) else [default]
    converted = [_convert(parameter.type, item)[0] for item in items]
    return converted if parameter.multiple else converted[0]


@dataclass(frozen=True)
class ResolvedParameters:
    values: dict[str, Any]  # chave → valor convertido (None = em branco)
    defaults: dict[str, Any]
    errors: list[Issue]


def _between_pairs(definition: ReportDefinition) -> list[tuple[str, str]]:
    """Pares (início, fim) de parâmetros usados juntos num “entre”."""
    pairs: list[tuple[str, str]] = []

    def walk(group: FilterGroup) -> None:
        for item in group.items:
            if isinstance(item, FilterGroup):
                walk(item)
            elif (
                isinstance(item, Condition)
                and item.operator == "between"
                and isinstance(item.param, list)
                and len(item.param) == 2
            ):
                pairs.append((item.param[0], item.param[1]))

    for dataset in definition.data.datasets:
        if dataset.filter is not None:
            walk(dataset.filter)
    return list(dict.fromkeys(pairs))


def resolve_parameters(
    definition: ReportDefinition, answers: Any, today: date | None = None
) -> ResolvedParameters:
    today = today or local_today()
    errors: list[Issue] = []
    if answers is None:
        answers = {}
    if not isinstance(answers, Mapping):
        return ResolvedParameters({}, {}, [Issue("values", "As respostas precisam ser um objeto.")])

    parameters = {parameter.key: parameter for parameter in definition.data.parameters}
    for key in answers:
        if key not in parameters:
            errors.append(Issue(f"values.{key}", f"O relatório não tem a pergunta “{key}”."))

    values: dict[str, Any] = {}
    defaults: dict[str, Any] = {}
    for key, parameter in parameters.items():
        path = f"values.{key}"
        defaults[key] = default_value(parameter, today)
        raw = answers.get(key)
        if _blank(raw):
            values[key] = defaults[key]
            if values[key] is None and parameter.required:
                errors.append(Issue(path, f"Informe “{parameter.label}”."))
            continue
        problem, value = _answer(parameter, raw)
        if problem:
            errors.append(Issue(path, f"{parameter.label}: {problem}"))
        values[key] = value

    for start, end in _between_pairs(definition):
        first, last = values.get(start), values.get(end)
        if first is not None and last is not None and first > last:
            first_label, last_label = parameters[start].label, parameters[end].label
            message = f"“{first_label}” não pode ser depois de “{last_label}”."
            errors.append(Issue(f"values.{start}", message))
    return ResolvedParameters(values, defaults, errors)


def split_list(text: str) -> list[str]:
    """“1016, 1017;2025” → ["1016", "1017", "2025"]: vírgula, ponto e vírgula ou quebra de linha
    separam (números da API usam ponto nas casas decimais); entre aspas, a vírgula é do valor
    (“"Silva, João", Souza”)."""
    items: list[str] = []
    current: list[str] = []
    quoted = False
    for char in text:
        if char == '"':
            quoted = not quoted
        elif char in ",;\n" and not quoted:
            items.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    items.append("".join(current).strip())
    return [item for item in items if item]


def _not_an_option(parameter: Parameter, raw: Any) -> str:
    listed = ", ".join(f"{o.value} ({o.label})" for o in parameter.options or [])
    return f"“{raw}” não é uma das opções. Use: {listed}."


def _answer(parameter: Parameter, raw: Any) -> tuple[str | None, Any]:
    """(problema, valor convertido) de uma resposta não vazia."""
    options = {option.value for option in parameter.options} if parameter.options else None
    if parameter.multiple:
        items = split_list(raw) if isinstance(raw, str) else raw if isinstance(raw, list) else [raw]
        # Itens em branco (“1016,,1017”) saem; repetidos saem mais abaixo.
        items = [item for item in items if not (isinstance(item, str) and not item.strip())]
        if not items:
            return "informe pelo menos um valor.", None
        if len(items) > MAX_LIST_VALUES:
            return f"escolha no máximo {MAX_LIST_VALUES} valores.", None
        converted: list[Any] = []
        for item in items:
            value, problem = _convert(parameter.type, item)
            if problem:
                return f"o valor “{item}” {problem}.", None
            if options is not None and value not in options:
                return _not_an_option(parameter, item), None
            if value not in converted:
                converted.append(value)  # repetidos saem
        return None, converted
    if isinstance(raw, list):
        return "informe um valor só.", None
    value, problem = _convert(parameter.type, raw)
    if problem:
        return f"o valor “{raw}” {problem}.", None
    if options is not None and value not in options:
        return _not_an_option(parameter, raw), None
    return None, value
