"""As coleções de casos da avaliação, as duas no banco fictício de RH."""

from tests.copilot_eval.cases import CASES
from tests.copilot_eval.completa_cases import COMPLETA
from tests.copilot_eval.harness import Case

SUITE_CASES: dict[str, list[Case]] = {"rh": CASES, "completa": COMPLETA}
