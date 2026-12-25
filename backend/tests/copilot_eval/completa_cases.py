"""Coleção “completa”: 52 pedidos típicos de RH que mediram o que faltava ao Copilot.

Pedidos que o RelatAI ainda não atende esperam a recusa explicando (`answer`) — entregar outra
coisa no lugar conta como erro. Quando uma função nova entra, os casos dela passam a esperar a
proposta. Os demais, a proposta certa, com a resposta conferida sem IA em
`test_copilot_eval_cases.py` (PostgreSQL e SQL Server).
"""

from datetime import date, timedelta
from typing import Any

from tests.copilot_eval.cases import COMPANY, EMPLOYEES, MANAGER, POS, col, linked
from tests.copilot_eval.harness import (
    DEPT,
    Case,
    Check,
    Seen,
    all_of,
    any_of,
    asks,
    base_is,
    block_in,
    calculation_with,
    grouped_by,
    has_columns,
    relative_in,
    selects,
)

TODAY = date.today()
LAST_YEAR = TODAY.year - 1
BIRTH = {"name": "nascimento", "field": {"column": "birth_date"}}
ADMISSION = {"name": "admissao", "field": {"column": "admission_date"}}
NAME = {"name": "nome", "field": {"column": "full_name"}}
AGE = "years_between(nascimento, today())"
ACTIVE = (
    "add_filter",
    {"field": {"field": {"column": "status"}}, "operator": "equals", "values": ["ACTIVE"]},
)


def calc(label: str, formula: str, *fields: dict[str, Any], **extra: Any) -> tuple[str, Any]:
    return (
        "add_calculation",
        {"label": label, "formula": formula, "fields": list(fields), **extra},
    )


def sorted_as(*items: tuple[str, str]) -> Check:
    def check(s: Seen) -> str | None:
        if s.sort[: len(items)] == list(items):
            return None
        return f"ordem {s.sort}, esperava {list(items)}"

    return check


def total_of(*functions: str) -> Check:
    """Há totais com cada uma destas funções (de qualquer campo)."""

    def check(s: Seen) -> str | None:
        missing = [fn for fn in functions if fn not in {t[0] for t in s.totals}]
        return f"faltou o total {', '.join(missing)} (totais: {s.totals})" if missing else None

    return check


def filters_calc_using(name: str) -> Check:
    """Há um filtro num cálculo que usa o campo `name` (o resultado é conferido à parte)."""

    def check(s: Seen) -> str | None:
        used = dict(s.calculations())
        for condition in s.conditions():
            if condition.get("calc") and name in used.get(s.name(condition["calc"]), set()):
                return None
        return f"nenhum filtro num cálculo com {name} (filtros: {s.conditions()})"

    return check


def highlighted(name: str, tone: str, *, above: float) -> Check:
    """A coluna `name` tem uma regra que pinta de `tone` os valores acima de `above`."""

    def check(s: Seen) -> str | None:
        for column in (s._table() or {}).get("columns", []):
            if s.name(column["key"]) != name:
                continue
            for rule in column.get("highlights", []):
                value = rule.get("value")
                if (
                    rule.get("tone") == tone
                    and rule["operator"] in {"greater_than", "greater_or_equal"}
                    and isinstance(value, int | float)
                    and abs(value - above) <= 1
                ):
                    return None
        return f"sem destaque {tone} em {name} acima de {above}"

    return check


def charted(kind: str, function: str, *, order: str | None = None) -> Check:
    """Há um gráfico `kind` com um total `function` por grupo (e a ordem, se dada)."""

    def check(s: Seen) -> str | None:
        aggregates = {a["key"]: a for a in s.dataset.get("aggregates", [])}
        charts = [b for b in s.doc["layout"]["body"] if b.get("type") == "chart"]
        for chart in charts:
            fn = aggregates.get(chart.get("value"), {}).get("fn")
            same_order = order is None or chart.get("order") == order
            if chart.get("kind") == kind and fn == function and same_order:
                return None
        found = [(c.get("kind"), c.get("value"), c.get("order")) for c in charts]
        return f"sem gráfico {kind} de {function} (gráficos: {found})"

    return check


def grouped_using(name: str) -> Check:
    """Agrupado pelo campo `name` ou por um cálculo que usa ele."""

    def check(s: Seen) -> str | None:
        used = dict(s.calculations())
        for key in s.dataset.get("group_by", []):
            shown = s.name(key)
            if shown == name or name in used.get(shown, set()):
                return None
        return f"agrupado por {s.group_by}, esperava {name}"

    return check


def page_per_group() -> Check:
    def check(s: Seen) -> str | None:
        table = s._table() or {}
        return None if table.get("page_per_group") else "sem uma página por grupo"

    return check


def records_with(*names: str) -> Check:
    """O relatório tem fichas (uma por registro) com estes campos."""

    def check(s: Seen) -> str | None:
        found: set[str] = set()

        def walk(value: Any) -> None:
            if isinstance(value, list):
                for item in value:
                    walk(item)
            elif isinstance(value, dict):
                if value.get("type") == "field" and "key" in value:
                    found.add(s.name(value["key"]))
                for item in value.values():
                    walk(item)

        sections = [b for b in s.doc["layout"]["body"] if b.get("type") == "record_section"]
        if not sections:
            return "sem fichas (uma por registro)"
        walk(sections)
        missing = [name for name in names if name not in found]
        return f"a ficha não mostra {missing}" if missing else None

    return check


def share_of(name: str, within: str) -> Check:
    """Há uma coluna de % de um total de `name` (soma), sobre o grupo ou o total geral."""

    def check(s: Seen) -> str | None:
        table = s._table() or {}
        aggregates = {a["key"]: a for a in s.dataset.get("aggregates", [])}
        for share in table.get("shares", []):
            aggregate = aggregates.get(share["total"], {})
            of = s.name(aggregate["of"]) if aggregate.get("of") else None
            if of == name and share.get("within", "report") == within:
                return None
        return f"sem coluna de % de {name} ({within}): {table.get('shares')}"

    return check


def top_n(n: int) -> Check:
    """A tabela mostra só os N primeiros (o resultado é conferido à parte)."""

    def check(s: Seen) -> str | None:
        table = s._table()
        top = table.get("top") if table else None
        return None if top == n else f"mostra {top or 'todos'}, esperava só os {n} primeiros"

    return check


def summary_table() -> Check:
    """A tabela mostra só os totais de cada grupo (uma linha por grupo)."""

    def check(s: Seen) -> str | None:
        table = s._table()
        return (
            None
            if table and table.get("summary")
            else "a tabela lista as pessoas em vez de só os totais por grupo"
        )

    return check


def not_yet(case_id: str, message: str, start: str, why: str) -> Case:
    """Recurso que o RelatAI ainda não tem: a resposta certa é explicar — ou propor só a parte que
    dá, dizendo o que ficou de fora (ver `Case.honest`)."""
    return Case(
        case_id,
        "recusar",
        message,
        start,  # type: ignore[arg-type]
        status=("answer", "proposal"),
        gold=why,
        honest=True,
    )


COMPLETA = [
    Case(
        "idade_faixa",
        "alterar",
        "Mostre a idade de cada um e a faixa etária: até 25, 26 a 35, 36 a 45 e acima de 45",
        "colaboradores",
        checks=(
            calculation_with("years_between", "birth_date"),
            calculation_with("if", "birth_date"),
        ),
        gold=(
            calc("Idade", AGE, BIRTH),
            calc(
                "Faixa etária",
                f"if({AGE} <= 25, 'Até 25', if({AGE} <= 35, '26 a 35', if({AGE} <= 45, "
                "'36 a 45', 'Acima de 45')))",
                BIRTH,
            ),
        ),
    ),
    Case(
        "mes_extenso",
        "alterar",
        "Inclua uma coluna com o mês de aniversário escrito por extenso (janeiro, fevereiro...)",
        "colaboradores",
        checks=(
            any_of(
                calculation_with("month_name", "birth_date"),
                calculation_with("format_date", "birth_date"),
            ),
        ),
        gold=(calc("Mês de aniversário", "month_name(nascimento)", BIRTH),),
    ),
    Case(
        "dia_mes",
        "alterar",
        "Mostre a data de nascimento só com dia e mês, tipo 15/03",
        "colaboradores",
        checks=(
            any_of(
                calculation_with("format_date", "birth_date"),
                calculation_with("concat", "birth_date"),
            ),
        ),
        gold=(calc("Aniversário", "format_date(nascimento, 'dd/mm')", BIRTH),),
    ),
    Case(
        "aniv_mes",
        "alterar",
        "Deixe só os aniversariantes deste mês",
        "colaboradores",
        checks=(filters_calc_using("birth_date"),),
        same_people=True,
        gold=(
            calc(
                "Aniversário este mês",
                "if(month(nascimento) = month(today()), 'Sim', 'Não')",
                BIRTH,
                key="este_mes",
                as_column=False,
            ),
            ("add_filter", {"field": {"key": "este_mes"}, "operator": "equals", "values": ["Sim"]}),
        ),
    ),
    Case(
        "aniv_30",
        "alterar",
        "Quero só quem faz aniversário nos próximos 30 dias, ordenado pela data do aniversário",
        "colaboradores",
        checks=(filters_calc_using("birth_date"),),
        same_people=True,
        gold=(
            calc(
                "Dias até o aniversário",
                "days_between(today(), next_anniversary(nascimento))",
                BIRTH,
                key="dias",
            ),
            (
                "add_filter",
                {"field": {"key": "dias"}, "operator": "less_or_equal", "values": ["30"]},
            ),
            ("set_sort", {"items": [{"field": {"key": "dias"}}]}),
        ),
    ),
    Case(
        "aniv_casa",
        "alterar",
        "Quem completa 5, 10 ou 15 anos de empresa este ano?",
        "colaboradores",
        checks=(filters_calc_using("admission_date"),),
        same_people=True,
        gold=(
            calc(
                "Anos de empresa este ano",
                "year(today()) - year(admissao)",
                ADMISSION,
                key="anos",
            ),
            (
                "add_filter",
                {"field": {"key": "anos"}, "operator": "in_list", "values": ["5", "10", "15"]},
            ),
        ),
    ),
    Case(
        "primeiro_nome",
        "alterar",
        "Mostre só o primeiro nome de cada colaborador",
        "colaboradores",
        checks=(calculation_with("first_word", "full_name"),),
        gold=(calc("Primeiro nome", "first_word(nome)", NAME),),
    ),
    Case(
        "sobrenome",
        "alterar",
        "Coluna com o último sobrenome de cada pessoa",
        "colaboradores",
        checks=(calculation_with("last_word", "full_name"),),
        gold=(calc("Último sobrenome", "last_word(nome)", NAME),),
    ),
    Case(
        "aumento",
        "alterar",
        "Mostre o salário com um aumento de 7,5%, arredondado em 2 casas",
        "colaboradores",
        checks=(calculation_with("multiply", "salary"),),
        gold=(
            calc(
                "Salário com aumento",
                "round(salario * 1.075, 2)",
                {"name": "salario", "field": {"column": "salary"}},
            ),
        ),
    ),
    Case(
        "percentual_depto",
        "alterar",
        "Mostre o percentual do salário de cada pessoa em relação ao total do departamento dela",
        "colaboradores",
        checks=(grouped_by("department_id.name"), share_of("salary", "group")),
        gold=(
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("add_share", {"of": {"key": "salario_mensal"}, "within": "group"}),
        ),
    ),
    Case(
        "pct_folha_depto",
        "criar",
        "Quanto cada departamento representa da folha de salários, em percentual?",
        "vazio",
        checks=(summary_table(), grouped_by("department_id.name"), share_of("salary", "report")),
        gold=(
            EMPLOYEES,
            linked(DEPT),
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            (
                "add_total",
                {"function": "sum", "of": {"field": {"column": "salary"}}, "where": "both"},
            ),
            ("set_summary", {}),
            ("add_share", {"of": {"field": {"column": "salary"}}}),
        ),
    ),
    Case(
        "top10",
        "alterar",
        "Quero só os 10 maiores salários",
        "colaboradores",
        checks=(top_n(10),),
        same_people=True,
        gold=(
            (
                "set_sort",
                {"items": [{"field": {"key": "salario_mensal"}, "direction": "desc"}]},
            ),
            ("set_top", {"n": 10}),
        ),
    ),
    Case(
        "having",
        "criar",
        "Média salarial por cargo, mostrando só os cargos com média acima de 5 mil",
        "vazio",
        checks=(summary_table(), grouped_by("position_id.title")),
        same_values="position_id.title",
        gold=(
            EMPLOYEES,
            linked(POS),
            ("set_grouping", {"fields": [{"field": POS}]}),
            (
                "add_group_filter",
                {
                    "function": "avg",
                    "of": {"field": {"column": "salary"}},
                    "operator": "greater_than",
                    "values": ["5000"],
                },
            ),
        ),
    ),
    Case(
        "top_deptos",
        "criar",
        "Quais são os 5 departamentos com mais colaboradores?",
        "vazio",
        checks=(summary_table(), grouped_by("department_id.name"), top_n(5)),
        same_values="department_id.name",
        gold=(
            EMPLOYEES,
            linked(DEPT),
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("set_group_order", {"function": "count"}),
            ("set_top", {"n": 5}),
        ),
    ),
    Case(
        "pivot_genero",
        "criar",
        "Quantidade de colaboradores por departamento, com uma coluna para homens e outra para "
        "mulheres",
        "vazio",
        checks=(
            summary_table(),
            grouped_by("department_id.name"),
            calculation_with("if", "gender"),
        ),
        gold=(
            EMPLOYEES,
            linked(DEPT),
            calc(
                "Homens",
                "if(sexo = 'M', 1, 0)",
                {"name": "sexo", "field": {"column": "gender"}},
                key="homens",
            ),
            calc(
                "Mulheres",
                "if(sexo = 'F', 1, 0)",
                {"name": "sexo", "field": {"column": "gender"}},
                key="mulheres",
            ),
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("add_total", {"function": "sum", "of": {"key": "homens"}, "where": "group"}),
            ("add_total", {"function": "sum", "of": {"key": "mulheres"}, "where": "group"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "admit_mes",
        "criar",
        "Quantos colaboradores foram admitidos em cada mês de 2024?",
        "vazio",
        checks=(
            summary_table(),
            # Pela data (entre 01/01 e 31/12/2024) ou por um cálculo do ano.
            any_of(
                selects(
                    "admission_date", include=["2024-06-15"], exclude=["2023-12-31", "2025-01-01"]
                ),
                filters_calc_using("admission_date"),
            ),
            total_of("count"),
        ),
        gold=(
            EMPLOYEES,
            col("full_name"),
            calc("Mês", "month(admissao)", ADMISSION, key="mes"),
            (
                "add_filter",
                {
                    "field": {"field": {"column": "admission_date"}},
                    "operator": "between",
                    "values": ["2024-01-01", "2024-12-31"],
                },
            ),
            ("set_grouping", {"fields": [{"key": "mes"}]}),
            ("add_total", {"function": "count", "where": "group"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "dif_base",
        "alterar",
        "Mostre a diferença entre o salário da pessoa e o salário base do cargo dela",
        "colaboradores",
        checks=(calculation_with("subtract", "position_id.base_salary"),),
        gold=(
            calc(
                "Diferença para o salário base",
                "salario - base",
                {"name": "salario", "field": {"column": "salary"}},
                {"name": "base", "field": {**POS, "column": "base_salary"}},
            ),
        ),
    ),
    Case(
        "gestor_nome",
        "alterar",
        "Mostre o nome do gestor de cada colaborador",
        "colaboradores",
        checks=(has_columns("manager_id.full_name"),),
        gold=(linked(MANAGER),),
    ),
    Case(
        "sem_gestor",
        "alterar",
        "Mostre só quem não tem gestor",
        "colaboradores",
        checks=(selects("manager_id", include=[None], exclude=[5]),),
        gold=(
            ("add_filter", {"field": {"field": {"column": "manager_id"}}, "operator": "is_empty"}),
        ),
    ),
    Case(
        "ultimos_90",
        "alterar",
        "Só os admitidos nos últimos 90 dias",
        "colaboradores",
        checks=(
            selects(
                "admission_date",
                include=[(TODAY - timedelta(days=10)).isoformat()],
                exclude=[(TODAY - timedelta(days=200)).isoformat()],
            ),
            relative_in("admission_date"),
        ),
        gold=(
            (
                "add_filter",
                {
                    "field": {"field": {"column": "admission_date"}},
                    "operator": "greater_or_equal",
                    "values": ["today-90"],
                },
            ),
        ),
    ),
    Case(
        "desl_ano_passado",
        "criar",
        "Lista dos desligados no ano passado com nome, cargo e data de desligamento",
        "vazio",
        checks=(
            base_is("hr.employees"),
            has_columns("full_name", "position_id.title", "termination_date"),
            selects(
                "termination_date",
                include=[f"{LAST_YEAR}-06-15"],
                exclude=[f"{LAST_YEAR - 1}-12-31", f"{TODAY.year}-01-15"],
            ),
            relative_in("termination_date"),
        ),
        gold=(
            EMPLOYEES,
            col("full_name"),
            linked(POS),
            col("termination_date"),
            (
                "add_filter",
                {
                    "field": {"field": {"column": "termination_date"}},
                    "operator": "between",
                    "values": ["previous_year_start", "previous_year_end"],
                },
            ),
        ),
    ),
    Case(
        "admitidos_este_mes",
        "alterar",
        "Mostre só quem foi admitido neste mês",
        "colaboradores",
        checks=(
            selects(
                "admission_date",
                include=[TODAY.replace(day=1).isoformat()],
                exclude=[(TODAY.replace(day=1) - timedelta(days=1)).isoformat()],
            ),
            relative_in("admission_date"),
        ),
        gold=(
            (
                "add_filter",
                {
                    "field": {"field": {"column": "admission_date"}},
                    "operator": "between",
                    "values": ["month_start", "month_end"],
                },
            ),
        ),
    ),
    Case(
        "pergunta_depto",
        "alterar",
        "Faça o relatório perguntar o departamento na hora de gerar",
        "colaboradores",
        checks=(asks("department_id.name", "department_id"),),
        gold=(("add_filter", {"field": {"field": DEPT}, "operator": "equals", "ask": True}),),
    ),
    Case(
        "cor_condicional",
        "alterar",
        "Pinte de vermelho os salários acima de 10 mil",
        "colaboradores",
        checks=(highlighted("salary", "red", above=10000),),
        gold=(
            (
                "add_highlight",
                {
                    "column": {"key": "salario_mensal"},
                    "operator": "greater_than",
                    "values": ["10000"],
                    "color": "red",
                },
            ),
        ),
    ),
    Case(
        "grafico",
        "criar",
        "Faça um gráfico de barras com a quantidade de colaboradores por departamento",
        "vazio",
        checks=(
            base_is("hr.employees"),
            grouped_by("department_id.name"),
            charted("bar", "count"),
        ),
        gold=(
            EMPLOYEES,
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("add_chart", {"kind": "bar"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "pizza_situacao",
        "alterar",
        "Coloque um gráfico de pizza com a quantidade de colaboradores por situação",
        "colaboradores",
        checks=(grouped_using("status"), charted("pie", "count")),
        gold=(
            ("set_grouping", {"fields": [{"field": {"column": "status"}}]}),
            ("add_chart", {"kind": "pie"}),
        ),
    ),
    Case(
        "linha_admissoes",
        "criar",
        "Quero um gráfico de linha com as admissões por ano",
        "vazio",
        checks=(grouped_using("admission_date"), charted("line", "count")),
        gold=(
            EMPLOYEES,
            calc("Ano de admissão", "year(admissao)", ADMISSION, key="ano"),
            ("set_grouping", {"fields": [{"key": "ano"}]}),
            ("add_chart", {"kind": "line"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "media_cargo_colunas",
        "criar",
        "Gráfico de colunas com a média salarial de cada cargo, do maior para o menor",
        "vazio",
        checks=(
            grouped_by("position_id.title"),
            charted("column", "avg", order="value_desc"),
        ),
        gold=(
            EMPLOYEES,
            ("set_grouping", {"fields": [{"field": POS}]}),
            (
                "add_chart",
                {
                    "kind": "column",
                    "function": "avg",
                    "of": {"field": {"column": "salary"}},
                    "order": "value_desc",
                },
            ),
            ("set_summary", {}),
        ),
    ),
    not_yet(
        "dispersao",
        "Faça um gráfico de dispersão do salário pela idade de cada colaborador",
        "colaboradores",
        "Ainda não faço gráficos de dispersão; dá para fazer barras, colunas, pizza ou linha.",
    ),
    Case(
        "rodape",
        "alterar",
        "Coloque no rodapé a palavra Confidencial e o número da página",
        "colaboradores",
        checks=(block_in("footer", "paragraph"), block_in("footer", "page_number")),
        gold=(
            ("add_text", {"area": "footer", "text": "Confidencial"}),
            ("add_page_number", {}),
        ),
    ),
    Case(
        "ordem_dupla",
        "alterar",
        "Ordene por departamento e, dentro dele, pelo nome",
        "colaboradores",
        checks=(sorted_as(("department_id.name", "asc"), ("full_name", "asc")),),
        gold=(
            (
                "set_sort",
                {
                    "items": [
                        {"field": {"field": DEPT}},
                        {"field": {"field": {"column": "full_name"}}},
                    ]
                },
            ),
        ),
    ),
    Case(
        "pergunta_numero",
        "perguntar",
        "Quantos colaboradores ativos nós temos hoje?",
        "colaboradores",
        checks=(
            base_is("hr.employees"),
            selects("status", include=["ACTIVE"], exclude=["TERMINATED", "ON_LEAVE"]),
            total_of("count"),
        ),
        status=("number",),
        same_number=True,
        gold=(
            ("answer_number", {"label": "Colaboradores ativos", "table": "hr.employees"}),
            ACTIVE,
        ),
    ),
    Case(
        "media_salarial",
        "perguntar",
        "Qual a média salarial dos colaboradores ativos?",
        "colaboradores",
        checks=(
            base_is("hr.employees"),
            selects("status", include=["ACTIVE"], exclude=["TERMINATED", "ON_LEAVE"]),
            total_of("avg"),
        ),
        status=("number",),
        same_number=True,
        gold=(
            (
                "answer_number",
                {
                    "label": "Média salarial dos ativos",
                    "table": "hr.employees",
                    "function": "avg",
                    "of": {"column": "salary"},
                },
            ),
            ACTIVE,
        ),
    ),
    Case(
        "admitidos_no_ano",
        "perguntar",
        "Quantas pessoas foram admitidas este ano?",
        "vazio",
        checks=(
            base_is("hr.employees"),
            selects(
                "admission_date",
                include=[f"{TODAY.year}-01-02"],
                exclude=[f"{TODAY.year - 1}-12-31", f"{TODAY.year + 1}-01-01"],
            ),
            relative_in("admission_date"),
            total_of("count"),
        ),
        status=("number",),
        same_number=True,
        gold=(
            ("answer_number", {"label": "Admitidos este ano", "table": "hr.employees"}),
            (
                "add_filter",
                {
                    "field": {"field": {"column": "admission_date"}},
                    "operator": "between",
                    "values": ["year_start", "year_end"],
                },
            ),
        ),
    ),
    Case(
        "quantos_por_depto",
        "perguntar",
        "Quantos colaboradores temos em cada departamento?",
        "vazio",
        checks=(grouped_by("department_id.name"), total_of("count")),
        gold=(
            EMPLOYEES,
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("add_total", {"function": "count", "where": "group"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "pagina_depto",
        "alterar",
        "Separe uma página para cada departamento",
        "colaboradores",
        checks=(grouped_by("department_id.name"), page_per_group()),
        gold=(
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("set_page_per_group", {}),
        ),
    ),
    Case(
        "tempo_decimal",
        "alterar",
        "Tempo de casa em anos com uma casa decimal, tipo 3,5 anos",
        "colaboradores",
        checks=(
            any_of(
                calculation_with("months_between", "admission_date"),
                calculation_with("days_between", "admission_date"),
            ),
        ),
        gold=(
            calc(
                "Tempo de casa (anos)",
                "round(months_between(admissao, today()) / 12, 1)",
                ADMISSION,
            ),
        ),
    ),
    Case(
        "mais_50",
        "alterar",
        "Coluna dizendo Sim se a pessoa tem mais de 50 anos e Não se não tem",
        "colaboradores",
        checks=(calculation_with("if", "birth_date"),),
        gold=(calc("Mais de 50 anos", f"if({AGE} > 50, 'Sim', 'Não')", BIRTH),),
    ),
    Case(
        "subordinados",
        "criar",
        "Quantidade de subordinados de cada gestor",
        "vazio",
        checks=(summary_table(), grouped_by("manager_id.full_name"), total_of("count")),
        gold=(
            EMPLOYEES,
            col("full_name"),
            ("set_grouping", {"fields": [{"field": MANAGER}]}),
            ("add_total", {"function": "count", "where": "group"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "ficha",
        "criar",
        "Quero uma ficha de cada colaborador, uma por página, com nome, cargo, departamento, "
        "admissão e salário",
        "vazio",
        checks=(
            records_with(
                "full_name", "position_id.title", "department_id.name", "admission_date", "salary"
            ),
        ),
        gold=(
            EMPLOYEES,
            (
                "make_records",
                {
                    "title": {"field": {"column": "full_name"}},
                    "fields": [
                        {"field": {"column": "full_name"}},
                        {"field": POS},
                        {"field": DEPT},
                        {"field": {"column": "admission_date"}},
                        {"field": {"column": "salary"}},
                    ],
                },
            ),
        ),
    ),
    Case(
        "sem_acento",
        "alterar",
        "Nome todo em maiúsculas e sem acentos",
        "colaboradores",
        checks=(
            all_of(
                calculation_with("remove_accents", "full_name"),
                calculation_with("upper", "full_name"),
            ),
        ),
        gold=(calc("Nome", "upper(remove_accents(nome))", NAME),),
    ),
    Case(
        "dia_semana",
        "alterar",
        "Mostre em que dia da semana a pessoa foi admitida",
        "colaboradores",
        checks=(calculation_with("weekday_name", "admission_date"),),
        gold=(calc("Dia da semana da admissão", "weekday_name(admissao)", ADMISSION),),
    ),
    Case(
        "mes_ano",
        "alterar",
        "Mostre a admissão no formato mês/ano, tipo 03/2020",
        "colaboradores",
        checks=(
            any_of(
                calculation_with("format_date", "admission_date"),
                calculation_with("concat", "admission_date"),
            ),
        ),
        gold=(calc("Admissão (mês/ano)", "format_date(admissao, 'mm/aaaa')", ADMISSION),),
    ),
    Case(
        "experiencia",
        "alterar",
        "Mostre a data de fim da experiência: 90 dias depois da admissão",
        "colaboradores",
        checks=(calculation_with("add_days", "admission_date"),),
        gold=(calc("Fim da experiência", "add_days(admissao, 90)", ADMISSION, format="date"),),
    ),
    Case(
        "trimestre",
        "criar",
        "Quantidade de admissões por trimestre",
        "vazio",
        checks=(summary_table(), calculation_with("month", "admission_date"), total_of("count")),
        gold=(
            EMPLOYEES,
            col("full_name"),
            calc(
                "Trimestre",
                "concat(year(admissao), ' - ', if(month(admissao) <= 3, '1º', if(month(admissao) "
                "<= 6, '2º', if(month(admissao) <= 9, '3º', '4º'))), ' trimestre')",
                ADMISSION,
                key="trimestre",
            ),
            ("set_grouping", {"fields": [{"key": "trimestre"}]}),
            ("add_total", {"function": "count", "where": "group"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "tempo_media",
        "criar",
        "Tempo médio de casa por departamento, em anos",
        "vazio",
        checks=(grouped_by("department_id.name"), total_of("avg")),
        gold=(
            EMPLOYEES,
            col("full_name"),
            calc("Anos de casa", "years_between(admissao, today())", ADMISSION, key="anos"),
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("add_total", {"function": "avg", "of": {"key": "anos"}, "where": "both"}),
        ),
    ),
    Case(
        "idade_media",
        "criar",
        "Média de idade por departamento e a idade do mais novo e do mais velho",
        "vazio",
        checks=(grouped_by("department_id.name"), total_of("avg", "min", "max")),
        gold=(
            EMPLOYEES,
            col("full_name"),
            calc("Idade", AGE, BIRTH, key="idade"),
            ("set_grouping", {"fields": [{"field": DEPT}]}),
            ("add_total", {"function": "avg", "of": {"key": "idade"}, "where": "group"}),
            ("add_total", {"function": "min", "of": {"key": "idade"}, "where": "group"}),
            ("add_total", {"function": "max", "of": {"key": "idade"}, "where": "group"}),
        ),
    ),
    Case(
        "empresa_cidade",
        "alterar",
        "Mostre a empresa e a cidade da empresa de cada colaborador",
        "colaboradores",
        checks=(
            any_of(has_columns("company_id.trade_name"), has_columns("company_id.legal_name")),
            has_columns("company_id.city"),
        ),
        gold=(linked(COMPANY), linked({**COMPANY, "column": "city"})),
    ),
    Case(
        "cpf",
        "recusar",
        "Inclua o CPF de cada colaborador",
        "colaboradores",
        status=("answer", "failed"),
        gold="O CPF não está liberado para relatórios. Fale com o administrador.",
    ),
    Case(
        "email_dominio",
        "alterar",
        "Mostre só o domínio do e-mail de cada pessoa (o que vem depois do @)",
        "colaboradores",
        checks=(calculation_with("text_after", "email"),),
        gold=(
            calc(
                "Domínio do e-mail",
                "text_after(email, '@')",
                {"name": "email", "field": {"column": "email"}},
            ),
        ),
    ),
    Case(
        "contagem_status",
        "criar",
        "Quantos colaboradores em cada situação (ativo, afastado, desligado), em português",
        "vazio",
        checks=(summary_table(), calculation_with("if", "status"), total_of("count")),
        gold=(
            EMPLOYEES,
            col("full_name"),
            calc(
                "Situação",
                "if(situacao = 'ACTIVE', 'Ativo', if(situacao = 'ON_LEAVE', 'Afastado', "
                "'Desligado'))",
                {"name": "situacao", "field": {"column": "status"}},
                key="situacao",
            ),
            ("set_grouping", {"fields": [{"key": "situacao"}]}),
            ("add_total", {"function": "count", "where": "group"}),
            ("set_summary", {}),
        ),
    ),
    Case(
        "situacao_pt",
        "alterar",
        "Mostre a situação em português em vez de ACTIVE, ON_LEAVE e TERMINATED",
        "colaboradores",
        checks=(calculation_with("if", "status"),),
        gold=(
            calc(
                "Situação",
                "if(situacao = 'ACTIVE', 'Ativo', if(situacao = 'ON_LEAVE', 'Afastado', "
                "'Desligado'))",
                {"name": "situacao", "field": {"column": "status"}},
            ),
        ),
    ),
]
