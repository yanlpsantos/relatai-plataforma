"""A avaliação com a IA de verdade só roda quando pedida (`make copilot-eval`): gasta a cota.

Sem `RELATAI_COPILOT_EVAL=1`, `test_live.py` nem é coletado — os testes de sempre nunca chamam
uma IA. No fim, o placar aparece no terminal e fica salvo em `backend/copilot-eval/`.
"""

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tests.copilot_eval.harness import report
from tests.copilot_eval.results import DATABASE, PROVIDER, RESULTS, SUITE

ENABLED = os.environ.get("RELATAI_COPILOT_EVAL") == "1"
collect_ignore = [] if ENABLED else ["test_live.py"]
BRASILIA = ZoneInfo("America/Sao_Paulo")
OUTPUT = Path(__file__).resolve().parents[2] / "copilot-eval"


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if not RESULTS:
        return
    now = datetime.now(BRASILIA)
    database = DATABASE[0] if DATABASE else ""
    suite = SUITE[0] if SUITE else "rh"
    text = report(
        RESULTS,
        provider=PROVIDER[0] if PROVIDER else "",
        database=database,
        suite=suite,
        today=now.date(),
    )
    OUTPUT.mkdir(exist_ok=True)
    tags = "".join(f"-{tag}" for tag in (suite if suite != "rh" else "", database) if tag)
    path = OUTPUT / f"{now.strftime('%Y-%m-%d-%H%M')}{tags}.md"
    path.write_text(text)
    terminalreporter.write_sep("=", "Avaliação do Copilot")
    terminalreporter.write_line(text)
    terminalreporter.write_line(f"Salvo em backend/copilot-eval/{path.name}")
