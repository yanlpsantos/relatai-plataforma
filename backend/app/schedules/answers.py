"""Respostas guardadas no agendamento → respostas do dia em que ele roda.

Cada pergunta pode ter uma resposta fixa (`{"value": …}`, no formato da API) ou uma data
relativa (`{"relative": "previous_month_start"}`), calculada no dia em que o relatório roda —
assim o envio do dia 1º sempre traz o mês que acabou. Sem resposta: o padrão do relatório.
"""

from datetime import date, datetime
from typing import Any

from app.reports.definition import RelativeDate, ReportDefinition
from app.reports.parameters import default_value

RELATIVE_LABELS = {
    "today": "o dia do envio",
    "month_start": "o início do mês do envio",
    "month_end": "o fim do mês do envio",
    "previous_month_start": "o início do mês anterior",
    "previous_month_end": "o fim do mês anterior",
    "year_start": "o início do ano",
    "year_end": "o fim do ano",
    "previous_year_start": "o início do ano passado",
    "previous_year_end": "o fim do ano passado",
}


def schedule_values(
    definition: ReportDefinition, answers: dict[str, Any], today: date
) -> dict[str, Any]:
    """As respostas para a API do relatório (`values`), calculadas para `today`."""
    parameters = {p.key: p for p in definition.data.parameters}
    values: dict[str, Any] = {}
    for key, answer in answers.items():
        parameter = parameters.get(key)
        if not isinstance(answer, dict):
            continue
        if "relative" in answer and parameter is not None:
            relative = parameter.model_copy(
                update={"default": RelativeDate(relative=answer["relative"])}
            )
            moment = default_value(relative, today)
            values[key] = moment.isoformat() if isinstance(moment, date | datetime) else moment
        elif "value" in answer:
            values[key] = answer["value"]
    return values
