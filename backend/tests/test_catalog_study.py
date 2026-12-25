"""“Estudar o banco com a IA”, no banco fictício no estilo de um ERP (`erp_demo`).

A IA aqui é a de teste: responde o que o teste manda, e o teste confere o que foi pedido a ela (só
estrutura, nunca dados), o que é guardado (só sugestões que fazem sentido) e o que entra no
catálogo (só o aprovado).
"""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog import study
from app.catalog.models import (
    CatalogRelationship,
    CatalogStudy,
    CatalogSuggestion,
    CatalogTable,
)
from app.copilot.fake import FakeProvider
from app.copilot.provider import AIConfigError, AIResult, ToolCall
from app.core.config import Settings
from app.jobs.worker import Worker
from tests.conftest import UserFactory, auth_header, login
from tests.test_catalog import create_source, discover, name_tables

PERSON = [{"from": n, "to": n} for n in ("cd_emp", "nr_mat")]


def answer(*tables: dict[str, Any]) -> AIResult:
    call = ToolCall("c1", "sugerir", {"tables": list(tables)})
    return AIResult(text="", tool_calls=(call,), model="ia-de-teste", input_tokens=900)


GOOD = answer(
    {
        "table": "erp.ben_tip",
        "label": "Benefícios",
        "description": "Benefícios oferecidos pela empresa.",
        "columns": [
            {"name": "cd_ben", "label": "Código do benefício"},
            {"name": "ds_ben", "label": "Nome do benefício"},
            {"name": "VL_PAD", "label": "Valor padrão"},  # maiúsculas não importam
            {"name": "NaoExiste", "label": "Campo inventado"},  # descartado
        ],
    },
    {
        "table": "erp.ben_pes",
        "label": "Benefícios dos colaboradores",
        "columns": [
            {"name": "dt_ini", "label": "Início"},
            {"name": "dt_fim", "label": "Início"},  # nome repetido: descartado
        ],
        "links": [
            {"to": "erp.cad_pes", "name": "Colaborador", "pairs": PERSON},
            {"to": "erp.ben_tip", "name": "Benefício", "pairs": [
                {"from": "cd_ben", "to": "cd_ben"}]},
            # Descartadas: não aponta para a chave inteira; tipos diferentes; tabela inventada.
            {"to": "erp.cad_pes", "name": "Pela metade", "pairs": PERSON[:1]},
            {"to": "erp.cad_crg", "name": "Cargo", "pairs": [
                {"from": "dt_ini", "to": "cd_crg"}]},
            {"to": "erp.NADA", "name": "Nada", "pairs": PERSON},
        ],
    },
    {"table": "erp.trn_cur", "label": "Cursos", "description": "Cursos e treinamentos."},
    {"table": "erp.cad_pes", "label": "Fora do lote"},  # descartado
)  # fmt: skip


@pytest.fixture
async def erp(
    client: AsyncClient, make_user: UserFactory, erp_demo: dict[str, Any]
) -> tuple[str, str]:
    """O ERP descoberto, só com os cadastros já nomeados (token do admin, fonte)."""
    token = await login(client, (await make_user(role="admin")).email)
    source = await create_source(client, token, erp_demo)
    await discover(client, token, source, ["erp"])
    await name_tables(
        client,
        token,
        source,
        {
            "cad_emp": "Empresas",
            "cad_logo": "Logos das empresas",
            "cad_crg": "Cargos",
            "cad_pes": "Colaboradores",
        },
    )
    return token, source


@pytest.fixture
def worker(settings: Settings, session_factory: async_sessionmaker[AsyncSession]) -> Worker:
    return Worker(settings, session_factory, worker_id="robo-teste")


def _url(source: str, path: str = "") -> str:
    return f"/api/v1/datasources/{source}/catalog/study{path}"


async def test_estudar_revisar_e_aprovar(
    client: AsyncClient,
    session: AsyncSession,
    worker: Worker,
    erp: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token, source = erp
    headers = auth_header(token)
    state = (await client.get(_url(source), headers=headers)).json()
    assert (state["candidates"], state["ai_available"], state["study"]) == (4, False, None)
    # Só as que começam com o prefixo pedido (maiúsculas não importam).
    benefits = await client.get(_url(source), params={"prefix": "BEN_"}, headers=headers)
    assert benefits.json()["candidates"] == 2
    off = await client.post(_url(source), json={}, headers=headers)
    assert off.status_code == 503

    fake = FakeProvider([GOOD])
    monkeypatch.setattr(study, "provider_for", lambda _settings: fake)
    started = await client.post(_url(source), json={}, headers=headers)
    assert started.status_code == 202, started.text
    assert (started.json()["status"], started.json()["table_count"]) == ("queued", 4)
    again = await client.post(_url(source), json={}, headers=headers)
    assert again.status_code == 409

    assert await worker.run_once() == 1
    # A IA recebeu só a estrutura: tabelas, campos, tipos e chaves — nenhum dado.
    [call] = fake.calls
    prompt = call.messages[0].content
    assert "erp.cad_pes (Colaboradores) [cd_emp, nr_mat]" in prompt
    assert "erp.ben_pes [chave: cd_emp, nr_mat, cd_ben, dt_ini]" in prompt
    assert "  - vl_ben: número decimal" in prompt
    assert "Vale-refeição" not in prompt and "Integração" not in prompt

    state = (await client.get(_url(source), headers=headers)).json()["study"]
    assert (state["status"], state["done_count"], state["model"]) == ("done", 4, "ia-de-teste")
    # 9 da IA (o resto foi descartado na conferência) e 4 ligações da própria estrutura.
    assert state["suggestion_count"] == state["pending_count"] == 13

    suggestions = (
        await client.get(_url(source, f"/{state['id']}/suggestions"), headers=headers)
    ).json()
    by_table = {item["table_name"]: item for item in suggestions}
    assert list(by_table) == ["ben_pes", "ben_tip", "trn_cur", "trn_pes"]
    benefit = by_table["ben_tip"]
    assert benefit["table"]["label"] == "Benefícios"
    assert [(c["column"], c["label"]) for c in benefit["columns"]] == [
        ("cd_ben", "Código do benefício"),
        ("ds_ben", "Nome do benefício"),
        ("vl_pad", "Valor padrão"),
    ]
    links = by_table["ben_pes"]["links"]
    assert [(link["name"], link["to_table"], link["pairs"]) for link in links] == [
        ("Colaborador", "Colaboradores", ["cd_emp = cd_emp", "nr_mat = nr_mat"]),
        ("Benefício", "Benefícios", ["cd_ben = cd_ben"]),  # o nome sugerido para ela
        ("Empresa", "Empresas", ["cd_emp = cd_emp"]),  # da estrutura: cd_emp é a chave dela
    ]
    # A IA não ligou os treinamentos; a estrutura liga (o nome vem do sugerido para o destino).
    trainings = by_table["trn_pes"]["links"]
    assert sorted((link["name"], link["to_table_name"]) for link in trainings) == [
        ("Colaborador", "cad_pes"),
        ("Curso", "trn_cur"),
        ("Empresa", "cad_emp"),
    ]
    assert [c["column"] for c in by_table["ben_pes"]["columns"]] == ["dt_ini"]

    # Alguém deu nome a “trn_cur” enquanto isso: a sugestão não passa por cima.
    tables = {
        t.name: t
        for t in await session.scalars(
            select(CatalogTable).where(CatalogTable.data_source_id == uuid.UUID(source))
        )
    }
    renamed = await client.patch(
        f"/api/v1/datasources/{source}/catalog/tables/{tables['trn_cur'].id}",
        json={"label": "Treinamentos"},
        headers=headers,
    )
    assert renamed.status_code == 200

    refused = benefit["columns"][2]["id"]
    every = [
        s["id"]
        for item in suggestions
        for s in [item["table"], *item["columns"], *item["links"]]
        if s is not None
    ]
    decided = await client.post(
        _url(source, f"/{state['id']}/decide"),
        json={"accept": [i for i in every if i != refused], "reject": [refused]},
        headers=headers,
    )
    assert decided.json() == {
        "accepted": 11,
        "rejected": 1,
        "skipped": ["trn_cur: alguém já deu nome a esta tabela; ficou como está."],
    }
    ids = {name: table.id for name, table in tables.items()}
    session.expire_all()

    async def table(name: str) -> CatalogTable:
        found = await session.get(CatalogTable, ids[name], populate_existing=True)
        assert found is not None
        return found

    benefits_table = await table("ben_tip")
    assert (benefits_table.label, benefits_table.from_ai) == ("Benefícios", True)
    assert (await table("trn_cur")).label == "Treinamentos"
    created = list(
        await session.scalars(
            select(CatalogRelationship).where(CatalogRelationship.from_table_id == ids["ben_pes"])
        )
    )
    assert sorted((r.name, r.origin) for r in created) == [
        ("Benefício", "ai"),
        ("Colaborador", "ai"),
        ("Empresa", "ai"),
    ]
    # Decidido não volta: a mesma decisão de novo não muda nada.
    repeat = await client.post(
        _url(source, f"/{state['id']}/decide"), json={"accept": every}, headers=headers
    )
    assert repeat.json()["accepted"] == 0
    left = (await client.get(_url(source), headers=headers)).json()["study"]["pending_count"]
    assert left == 1  # só a sugestão da tabela que alguém já tinha nomeado
    # Estudar de novo: as que ganharam nome não entram mais.
    state = (await client.get(_url(source), headers=headers)).json()
    assert state["candidates"] == 1  # só trn_pes continua sem nome


async def test_falha_da_ia_fica_no_estudo(
    client: AsyncClient,
    session: AsyncSession,
    worker: Worker,
    erp: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token, source = erp
    fake = FakeProvider([AIConfigError("Chave da IA recusada.")])
    monkeypatch.setattr(study, "provider_for", lambda _settings: fake)
    started = await client.post(_url(source), json={"prefix": "ben_"}, headers=auth_header(token))
    assert started.json()["table_count"] == 2
    await worker.run_once()
    state = (await client.get(_url(source), headers=auth_header(token))).json()["study"]
    assert state["status"] == "failed"
    assert state["error"].startswith("A IA recusou o pedido:")
    # Falhou: dá para começar outro.
    fake.reply(answer())
    again = await client.post(_url(source), json={"prefix": "ben_"}, headers=auth_header(token))
    assert again.status_code == 202
    await worker.run_once()
    finished = await session.scalar(
        select(CatalogStudy).where(CatalogStudy.id == uuid.UUID(again.json()["id"]))
    )
    # A IA não sugeriu nada: ficam só as ligações que a estrutura mostra (colaborador, benefício,
    # empresa — todas de ben_pes).
    assert finished is not None and (finished.status, finished.suggestion_count) == ("done", 3)
    rows = await session.scalars(
        select(CatalogSuggestion).where(CatalogSuggestion.study_id == finished.id)
    )
    assert {row.kind for row in rows} == {"link"}


async def test_regras_do_estudo(
    client: AsyncClient,
    make_user: UserFactory,
    erp: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token, source = erp
    monkeypatch.setattr(study, "provider_for", lambda _settings: FakeProvider())
    nothing = await client.post(_url(source), json={"prefix": "XYZ"}, headers=auth_header(token))
    assert nothing.status_code == 422
    assert "nenhuma começa com “XYZ”" in nothing.json()["error"]["message"]
    monkeypatch.setattr(study, "MAX_TABLES", 3)
    too_many = await client.post(_url(source), json={}, headers=auth_header(token))
    assert too_many.status_code == 422
    assert "Informe o começo do nome" in too_many.json()["error"]["message"]
    analyst = await login(client, (await make_user(role="analyst")).email)
    assert (await client.get(_url(source), headers=auth_header(analyst))).status_code == 403


def test_nomes_das_ligacoes_da_estrutura() -> None:
    assert [
        study._singular(name)
        for name in ("Colaboradores", "Empresas", "Filiais", "Situações", "Cidades", "Benefícios")
    ] == ["Colaborador", "Empresa", "Filial", "Situação", "Cidade", "Benefício"]
    assert study._singular("Treinamentos dos colaboradores") == "Treinamento dos colaboradores"
    assert study._link_name("Código da cidade") == "Cidade"
    assert study._link_name("código do cargo") == "Cargo"
    assert study._link_name("Escala") == "Escala"
    assert study._link_name(None) is None
