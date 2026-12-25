"""Quando um agendamento roda: o próximo horário e a frase em português (horário de Brasília)."""

import calendar
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from app.reports.parameters import TIMEZONE

Frequency = Literal["daily", "weekly", "monthly"]
WEEKDAYS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
WEEKDAYS_PLURAL = ("segundas", "terças", "quartas", "quintas", "sextas", "sábados", "domingos")


def _clock(text: str) -> time:
    hours, minutes = text.split(":")
    return time(int(hours), int(minutes))


def _runs_on(
    day: date, frequency: Frequency, weekdays: Sequence[int], month_day: int | None
) -> bool:
    if frequency == "daily":
        return True
    if frequency == "weekly":
        return day.weekday() in weekdays
    last = calendar.monthrange(day.year, day.month)[1]
    return day.day == min(month_day or 1, last)


def next_run(
    frequency: Frequency,
    weekdays: Sequence[int],
    month_day: int | None,
    time_of_day: str,
    after: datetime,
) -> datetime:
    """O primeiro horário depois de `after` (em UTC)."""
    clock = _clock(time_of_day)
    local = after.astimezone(TIMEZONE)
    day = local.date()
    for _ in range(400):  # mais que um ano: sempre acha (mensal no dia 31 incluso)
        if _runs_on(day, frequency, weekdays, month_day):
            moment = datetime.combine(day, clock, TIMEZONE)
            if moment > local:
                return moment.astimezone(UTC)
        day += timedelta(days=1)
    raise ValueError("Agendamento sem nenhum dia válido.")


def upcoming(
    frequency: Frequency,
    weekdays: Sequence[int],
    month_day: int | None,
    time_of_day: str,
    after: datetime,
    count: int = 3,
) -> list[datetime]:
    runs: list[datetime] = []
    moment = after
    for _ in range(count):
        moment = next_run(frequency, weekdays, month_day, time_of_day, moment)
        runs.append(moment)
    return runs


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " e " + items[-1]


def describe(
    frequency: Frequency, weekdays: Sequence[int], month_day: int | None, time_of_day: str
) -> str:
    """“Todo dia às 08:00”, “Segundas e quartas às 07:30”, “Todo dia 1º às 08:00”."""
    at = f"às {time_of_day}"
    if frequency == "daily":
        return f"Todo dia {at}"
    if frequency == "weekly":
        days = sorted(set(weekdays))
        if days == [0, 1, 2, 3, 4]:
            return f"De segunda a sexta {at}"
        if len(days) == 7:
            return f"Todo dia {at}"
        return f"{_join([WEEKDAYS_PLURAL[d] for d in days]).capitalize()} {at}"
    day = month_day or 1
    shown = "1º" if day == 1 else str(day)
    note = " (ou o último dia do mês)" if day > 28 else ""
    return f"Todo dia {shown}{note} {at}"
