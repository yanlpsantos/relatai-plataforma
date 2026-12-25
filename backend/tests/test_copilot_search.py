"""A busca do Copilot num banco grande de ERP (nomes técnicos, chaves compostas, centenas de
tabelas): o pedido em palavras da pessoa leva às tabelas e campos certos."""

from typing import Any

import pytest

from app.copilot.catalog_view import CatalogView, ColumnInfo, LinkInfo, TableInfo
from app.copilot.context import catalog_section, find_path, hints_section, search_catalog

EMPTY: dict[str, Any] = {"data": {"datasets": [{"root": None}]}}
PERSON = ("cd_emp", "nr_mat")
PERSON_COLUMNS = {"cd_emp": "Código da empresa", "nr_mat": "Matrícula"}

# Tabela → (nome amigável, campos).
TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "cad_pes": (
        "Colaboradores",
        {
            **PERSON_COLUMNS,
            "nm_pes": "Nome",
            "cd_crg": "Código do cargo",
            "cd_lot": "Código da lotação",
            "cd_fil": "Código da filial",
        },
    ),
    "cad_crg": ("Cargos", {"cd_crg": "Código do cargo", "ds_crg": "Título do cargo"}),
    "cad_lot": ("Lotações", {"cd_lot": "Código da lotação", "ds_lot": "Nome da lotação"}),
    "cad_ccu": ("Centros de custo", {"cd_ccu": "Código", "ds_ccu": "Nome do centro de custo"}),
    "cad_fil": (
        "Filiais",
        {"cd_fil": "Código da filial", "nm_fil": "Nome da filial", "cd_cid": "Código da cidade"},
    ),
    "cad_cid": ("Cidades", {"cd_cid": "Código da cidade", "nm_cid": "Nome da cidade"}),
    "pes_end": ("Endereços", {**PERSON_COLUMNS, "cd_cid": "Código da cidade"}),
    "pes_dep": (
        "Dependentes",
        {**PERSON_COLUMNS, "nm_dep": "Nome do dependente", "gr_par": "Grau de parentesco"},
    ),
    "pes_afa": (
        "Afastamentos",
        {**PERSON_COLUMNS, "dt_ini": "Data de início", "dt_fim": "Data de fim"},
    ),
    "fol_ver": (
        "Verbas do holerite",
        {**PERSON_COLUMNS, "ds_ver": "Nome da verba", "vl_ver": "Valor da verba"},
    ),
}
LINKS = [
    ("cad_pes", ("cd_crg",), "cad_crg", "Cargo"),
    ("cad_pes", ("cd_lot",), "cad_lot", "Lotação"),
    ("cad_pes", ("cd_fil",), "cad_fil", "Filial"),
    ("cad_pes", PERSON, "pes_end", "Endereço"),
    ("cad_fil", ("cd_cid",), "cad_cid", "Cidade"),
    ("pes_end", ("cd_cid",), "cad_cid", "Cidade"),
    ("pes_dep", PERSON, "cad_pes", "Colaborador"),
    ("pes_afa", PERSON, "cad_pes", "Colaborador"),
    ("fol_ver", PERSON, "cad_pes", "Colaborador"),
]
FILLERS = 280  # tabelas sem nome amigável, no meio das quais o Copilot precisa achar as certas


def _table(name: str, label: str, columns: dict[str, str]) -> TableInfo:
    return TableInfo(
        schema="erp",
        name=name,
        label=label,
        columns={
            column: ColumnInfo(name=column, label=text, logical_type="text")
            for column, text in columns.items()
        },
    )


@pytest.fixture(scope="module")
def erp() -> CatalogView:
    named = [_table(name, label, columns) for name, (label, columns) in TABLES.items()]
    fillers = [_table(f"aux_{n:03d}", f"aux_{n:03d}", {"cd_reg": "cd_reg"}) for n in range(FILLERS)]
    return CatalogView(
        tables={table.key: table for table in [*fillers, *named]},
        links=[
            LinkInfo(source=("erp", source), via=via, target=("erp", target), name=name, to=via)
            for source, via, target, name in LINKS
        ],
    )


def based_on(table: str) -> dict[str, Any]:
    return {"data": {"datasets": [{"root": {"schema": "erp", "table": table}}]}}


def candidates(catalog: CatalogView, message: str) -> list[str]:
    hints = hints_section(EMPTY, catalog, message)
    return [line.split()[4] for line in hints.splitlines() if line.startswith("Se a base for")]


@pytest.mark.parametrize(
    ("message", "first"),
    [
        ("Quero a lista de funcionários com a função e o setor de cada um", "erp.cad_pes"),
        ("Dependentes de cada colaborador com o grau de parentesco", "erp.pes_dep"),
        ("Histórico de licenças com as datas de início e fim", "erp.pes_afa"),
        ("Valores do contracheque de cada um por rubrica", "erp.fol_ver"),
        ("Lista de ocupações", "erp.cad_crg"),
        ("Lista dos centros de custo", "erp.cad_ccu"),
    ],
)
def test_o_pedido_leva_a_tabela_certa(erp: CatalogView, message: str, first: str) -> None:
    assert candidates(erp, message)[0] == first


def test_catalogo_grande_mostra_primeiro_as_tabelas_com_nome(erp: CatalogView) -> None:
    lines = catalog_section(EMPTY, erp).splitlines()
    assert len(erp.tables) == len(TABLES) + FILLERS
    assert {line.split(": ")[1] for line in lines[1 : len(TABLES) + 1]} == {
        label for label, _ in TABLES.values()
    }
    assert lines[-1].endswith("sem nome amigável (use search_catalog ou list_tables)")


def test_campos_longe_da_base_ja_vem_com_o_caminho(erp: CatalogView) -> None:
    """Das verbas do holerite até o cargo: duas ligações (colaborador, depois cargo)."""
    path = (
        '{"links": [{"via": ["cd_emp", "nr_mat"], "table": "erp.cad_pes"}, '
        '{"via": ["cd_crg"], "table": "erp.cad_crg"}], "column": "ds_crg"}'
    )
    found = search_catalog(based_on("fol_ver"), erp, "função")
    assert path in next(line for line in found.splitlines() if "› ds_crg" in line)
    # Na tabela ligada, o código já traz o caminho pronto até o nome.
    hints = hints_section(EMPTY, erp, "Verbas do holerite com o nome e o cargo")
    codes = [line for line in hints.splitlines() if line.startswith("  - cd_crg: Código do cargo")]
    assert any(f"mostre ds_crg (Título do cargo): use {path}" in line for line in codes)


def test_dois_caminhos_ate_a_mesma_tabela(erp: CatalogView) -> None:
    """A cidade do endereço e a da filial, do mesmo tamanho: a IA escolhe pelo sentido."""
    lines = find_path(based_on("pes_dep"), erp, "erp.cad_cid").splitlines()
    assert lines[0].startswith("Caminhos de erp.pes_dep até erp.cad_cid")
    paths = [line.split(" — use ")[0] for line in lines[1:3]]
    assert sorted(path[3:] for path in paths) == [
        "Dependentes → “Colaborador” → Colaboradores → “Endereço” → Endereços → “Cidade” → Cidades",
        "Dependentes → “Colaborador” → Colaboradores → “Filial” → Filiais → “Cidade” → Cidades",
    ]
    assert "  - nm_cid: Nome da cidade (texto)" in lines
