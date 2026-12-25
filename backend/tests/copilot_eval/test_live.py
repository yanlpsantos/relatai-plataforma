"""Cada pedido com a IA configurada no .env (`make copilot-eval`), no banco fictício de RH em
PostgreSQL ou, com `RELATAI_COPILOT_EVAL_BANCO=sqlserver`, em SQL Server."""

import asyncio
import os

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.copilot.factory import build_provider
from app.copilot.provider import AIProvider
from app.core.config import Settings
from tests.conftest import UserFactory
from tests.copilot_eval.harness import DATABASES, SUITES, Case, connection_for, prepare, run_case
from tests.copilot_eval.results import DATABASE, PROVIDER, RESULTS, SUITE
from tests.copilot_eval.suites import SUITE_CASES

# Pausa entre os pedidos: a camada gratuita limita os pedidos por minuto.
PAUSE = float(os.environ.get("RELATAI_COPILOT_EVAL_PAUSE", "3"))
DATABASE[:] = [os.environ.get("RELATAI_COPILOT_EVAL_BANCO") or "postgresql"]
SUITE[:] = [os.environ.get("RELATAI_COPILOT_EVAL_SUITE") or "rh"]
CASES = SUITE_CASES.get(SUITE[0], [])


@pytest.fixture(scope="session")
def live_provider() -> AIProvider:
    if SUITE[0] not in SUITES:
        pytest.fail(f"Coleção desconhecida: {SUITE[0]} (use uma de: {', '.join(SUITES)}).")
    if DATABASE[0] not in DATABASES:
        pytest.fail(f"Banco desconhecido: {DATABASE[0]} (use um de: {', '.join(DATABASES)}).")
    provider = build_provider(Settings())
    if provider is None:
        pytest.fail("Copilot desligado: defina RELATAI_AI_PROVIDER e RELATAI_AI_API_KEY no .env.")
    PROVIDER[:] = [f"{provider.name} · {provider.model}"]
    return provider


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
async def test_pedido(
    case: Case,
    live_provider: AIProvider,
    request: pytest.FixtureRequest,
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
    settings: Settings,
) -> None:
    if RESULTS:
        await asyncio.sleep(PAUSE)
    database = DATABASE[0]
    connection = connection_for(request, database)
    env = await prepare(client, session, session_factory, make_user, database, connection, settings)
    result = await run_case(case, env, live_provider)
    RESULTS.append(result)
    assert result.ok, "\n".join(result.problems)
