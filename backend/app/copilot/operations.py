"""As operações do Copilot: o “idioma” em que a IA propõe mudanças num relatório.

Lista fechada (ver docs/AI_ARCHITECTURE.md). Cada operação vira uma ferramenta para a IA (nome,
para que serve e os argumentos); o que ela devolve é conferido aqui (estrutura) e na aplicação
(contra o relatório e o catálogo) — e o resultado final passa pela mesma validação de uma edição
manual. A IA não escreve SQL nem HTML: textos são texto puro.

Convenções que a IA segue (e o contexto mostra):

- Campos que já estão no relatório são citados pela **chave** (`key`).
- Campos novos vêm do catálogo como **caminho**: a tabela base, as ligações seguidas (`links`) e o
  nome técnico da coluna (`column`).
- Posições e números (coluna, filtro, bloco) contam a partir de 1, na ordem em que aparecem.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from app.copilot.provider import ToolSpec
from app.reports.definition import Align, Format, Operator

Text = Annotated[str, Field(min_length=1, max_length=2000)]
Title = Annotated[str, Field(max_length=120)]
Area = Literal["header", "body", "footer"]


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LinkStep(_Op):
    via: list[str] = Field(
        min_length=1, max_length=10, description="Campos técnicos da tabela de origem da ligação."
    )
    table: str = Field(description="Tabela de destino, como 'schema.tabela'.")


class FieldPath(_Op):
    """Um campo do catálogo, a partir da tabela base do relatório."""

    links: list[LinkStep] = Field(
        default=[],
        max_length=5,
        description="Ligações seguidas a partir da tabela base (vazio = campo da própria base).",
    )
    column: str = Field(min_length=1, max_length=128, description="Nome técnico da coluna.")


class KeyOrField(_Op):
    """Um campo que já está no relatório (`key`) ou um campo do catálogo (`field`)."""

    key: str | None = Field(default=None, description="Chave de um campo do relatório.")
    field: FieldPath | None = Field(default=None, description="Campo do catálogo.")

    @model_validator(mode="before")
    @classmethod
    def _bare_path(cls, data: Any) -> Any:
        """Aceita o caminho do catálogo sem o `field` em volta (`{"column": "status"}`): alguns
        modelos mandam assim, e o sentido é o mesmo."""
        if isinstance(data, dict) and not {"key", "field"} & data.keys() and "column" in data:
            return {"field": data}
        return data


# --- Dados ---------------------------------------------------------------------------------------


class SetBaseTable(_Op):
    """Escolhe a tabela base (só em relatório ainda sem campos)."""

    op: Literal["set_base_table"] = "set_base_table"
    table: str = Field(description="Tabela base, como 'schema.tabela'.")


class AddColumn(_Op):
    """Inclui um campo do catálogo como coluna da tabela do relatório."""

    op: Literal["add_column"] = "add_column"
    field: FieldPath
    title: Title | None = Field(default=None, description="Título próprio da coluna (opcional).")
    position: int | None = Field(
        default=None, ge=1, description="Posição (1 = primeira). Sem posição: no fim."
    )


class RemoveColumn(_Op):
    """Retira uma coluna da tabela."""

    op: Literal["remove_column"] = "remove_column"
    key: str


class MoveColumn(_Op):
    """Muda a coluna de posição."""

    op: Literal["move_column"] = "move_column"
    key: str
    position: int = Field(ge=1, description="Nova posição (1 = primeira).")


class RenameColumn(_Op):
    """Muda o título da coluna (vazio volta ao nome do campo)."""

    op: Literal["rename_column"] = "rename_column"
    key: str
    title: Title


class SetColumnFormat(_Op):
    """Muda como a coluna mostra os valores (vazio volta ao padrão)."""

    op: Literal["set_column_format"] = "set_column_format"
    key: str
    format: Format | None = None


class AddFilter(_Op):
    """Mostra só os registros que atendem a uma condição — num campo do catálogo ou do relatório,
    ou num cálculo do relatório (pela key: ex.: idade > 50, dias até o aniversário ≤ 30)."""

    op: Literal["add_filter"] = "add_filter"
    field: KeyOrField
    operator: Operator
    values: list[str] = Field(
        default=[],
        max_length=1000,
        description=(
            "Valores como texto: 1 (a maioria), 2 (between: de, até), vários (in_list) ou nenhum "
            "(is_empty, is_not_empty, ou quando ask=true). Datas AAAA-MM-DD ou relativas, "
            "calculadas a cada vez que o relatório roda: today, today-90, today+30, month_start, "
            "month_end, previous_month_start, previous_month_end, year_start, year_end, "
            "previous_year_start, previous_year_end; números com ponto; sim/não como true/false."
        ),
    )
    ask: bool = Field(
        default=False, description="Perguntar o valor a quem roda o relatório, em vez de fixar."
    )
    question: Title | None = Field(
        default=None, description="Texto da pergunta (com ask=true). Padrão: o nome do campo."
    )


class RemoveFilter(_Op):
    """Retira um filtro (pelo número, na ordem em que aparecem)."""

    op: Literal["remove_filter"] = "remove_filter"
    number: int = Field(ge=1)


class SetFilterLogic(_Op):
    """Se os filtros valem todos juntos (and) ou basta um (or)."""

    op: Literal["set_filter_logic"] = "set_filter_logic"
    logic: Literal["and", "or"]


class SortItem(_Op):
    field: KeyOrField
    direction: Literal["asc", "desc"] = "asc"


class SetSort(_Op):
    """Define a ordem dos registros (substitui a atual; lista vazia = sem ordem)."""

    op: Literal["set_sort"] = "set_sort"
    items: list[SortItem] = Field(max_length=10)


class SetGrouping(_Op):
    """Agrupa os registros (substitui o agrupamento atual; lista vazia = sem agrupar)."""

    op: Literal["set_grouping"] = "set_grouping"
    fields: list[KeyOrField] = Field(max_length=5)


class AddTotal(_Op):
    """Inclui um total na tabela (no fim, em cada grupo ou nos dois)."""

    op: Literal["add_total"] = "add_total"
    function: Literal["count", "count_distinct", "sum", "avg", "min", "max"]
    of: KeyOrField | None = Field(
        default=None, description="Campo somado/contado (não vale para count)."
    )
    where: Literal["report", "group", "both"] = "report"
    label: Title | None = None


class FormulaField(_Op):
    name: str = Field(
        pattern=r"^[a-z_][a-z0-9_]{0,39}$", description="Nome do campo dentro da fórmula."
    )
    field: FieldPath


class AddCalculation(_Op):
    """Inclui um campo calculado (ex.: anos de casa, idade, data do aniversário de admissão, conta
    entre números, textos juntos) e, por padrão, a coluna dele na tabela.

    Fórmula: campos (pelo nome dado em `fields`, ou a chave/nome de um campo ou cálculo do
    relatório), números, textos entre aspas, datas 'AAAA-MM-DD', + - * / e parênteses,
    comparações (= <> > < >= <=), and/or/not, e as funções:
    - condição: if(condição, se sim, se não), is_empty(x), coalesce(a, b);
    - datas: today(), year(d), month(d), day(d), add_years(d, n), add_months(d, n),
      add_days(d, n), next_anniversary(d) (o próximo aniversário; hoje, se for hoje),
      years_between(d1, d2), months_between(d1, d2), days_between(d1, d2) (completos),
      interval_text(d1, d2) (o tempo por extenso: “1 ano, 2 meses e 3 dias”),
      weekday_name(d) (“Segunda-feira”), month_name(d) (“Março”), format_date(d, jeito) com
      jeito = 'dd/mm', 'mm/aaaa', 'dd/mm/aaaa', 'mês de aaaa' (“março de 2020”), 'dd de mês',
      'dd de mês de aaaa' ou 'aaaa-mm' (“2026-03”: o mês em ordem, para colunas mês a mês);
    - números: round(x, casas), abs(x);
    - textos: concat(a, b, ...) (textos e números inteiros), upper(t), lower(t), trim(t),
      left(t, n), right(t, n), length(t), first_word(t), last_word(t), text_before(t, 'x'),
      text_after(t, 'x') (o que vem antes/depois de um pedaço), remove_accents(t),
      replace(t, 'de', 'para').
    Uma condição sozinha não vira coluna: use dentro do if. Tempo pedido “em meses e dias”, “em
    anos, meses e dias” ou “quanto falta” por extenso: interval_text — nunca só um número de dias.
    Exemplos: anos de casa = years_between(admissao, today()); anos de casa com decimais (3,5) =
    round(months_between(admissao, today()) / 12, 1); tempo de casa por extenso =
    interval_text(admissao, today()); quanto falta para o aniversário (“8 meses e 15 dias”) =
    interval_text(today(), next_anniversary(nascimento)); dias até o aniversário =
    days_between(today(), next_anniversary(nascimento)); fim da experiência (90 dias) =
    add_days(admissao, 90); aniversário (“15/03”) = format_date(nascimento, 'dd/mm'); mês de
    aniversário por extenso = month_name(nascimento); primeiro nome = first_word(nome); último
    sobrenome = last_word(nome); domínio do e-mail = text_after(email, '@'); idade em texto =
    concat(years_between(nascimento, today()), ' anos'); salário anual = salario * 12; faixa =
    if(salario > 5000, 'Alto', if(salario > 3000, 'Médio', 'Baixo')); bônus = if(anos >= 5 and
    situacao = 'ACTIVE', salario * 0.1, 0); salário com bônus = salario + coalesce(bonus, 0);
    13º proporcional = round(salario / 12 * month(today()), 2).
    """

    op: Literal["add_calculation"] = "add_calculation"
    label: Title = Field(description="Nome do cálculo (título da coluna).")
    formula: str = Field(min_length=1, max_length=500)
    fields: list[FormulaField] = Field(
        default=[],
        max_length=10,
        description="Campos do catálogo usados na fórmula, cada um com um nome curto.",
    )
    format: Format | None = Field(
        default=None, description="Como mostrar (ex.: date, integer, currency_brl)."
    )
    key: str | None = Field(
        default=None,
        pattern=r"^[a-z][a-z0-9_]{0,39}$",
        description="Chave do cálculo, para usá-lo em ordem, filtro, agrupamento ou total na "
        "mesma proposta (opcional).",
    )
    as_column: bool = Field(default=True, description="Mostrar como coluna da tabela.")
    position: int | None = Field(
        default=None, ge=1, description="Posição da coluna (1 = primeira)."
    )


class RemoveTotal(_Op):
    """Retira um total da tabela."""

    op: Literal["remove_total"] = "remove_total"
    key: str


# --- Página e aparência ---------------------------------------------------------------------------


class SetPage(_Op):
    """Orientação, margens e tamanho da letra."""

    op: Literal["set_page"] = "set_page"
    orientation: Literal["portrait", "landscape"] | None = None
    margins_mm: list[float] | None = Field(
        default=None,
        min_length=4,
        max_length=4,
        description="Margens em mm: topo, direita, base, esquerda (0 a 50).",
    )
    font_size: int | None = Field(
        default=None,
        ge=6,
        le=24,
        description="Tamanho da letra em pt, como no Word (padrão 9; ex.: 11 = maior).",
    )


class SetTableStyle(_Op):
    """Aparência da tabela e a mensagem quando não há registros."""

    op: Literal["set_table_style"] = "set_table_style"
    lines: Literal["rows", "grid", "none"] | None = None
    striped: bool | None = None
    compact: bool | None = None
    empty_message: Title | None = None


class SetSummary(_Op):
    """Só os totais de cada grupo: uma linha por grupo (os campos do agrupamento e os totais por
    grupo), sem a lista de registros — para “quantos por departamento”, “admissões por mês”,
    “homens e mulheres por departamento”. Precisa de agrupamento (set_grouping) e de um total
    por grupo (add_total com where group/both; sem nenhum, entra a quantidade). Venha depois
    deles na proposta."""

    op: Literal["set_summary"] = "set_summary"
    on: bool = Field(default=True, description="true = só os totais; false = volta a listar.")


class SetTop(_Op):
    """Só os N primeiros, pela ordem do relatório: “os 10 maiores salários” = set_sort do maior
    para o menor + set_top 10. Na tabela de totais por grupo, os N primeiros grupos (“os 5
    departamentos com mais gente” = set_group_order + set_top 5). Os totais contam só o que
    aparece. n vazio = todos."""

    op: Literal["set_top"] = "set_top"
    n: int | None = Field(default=None, ge=1, le=1000)


GroupFunction = Literal["count", "count_distinct", "sum", "avg", "min", "max"]


class AddGroupFilter(_Op):
    """Mostra só os grupos cujo total atende à condição — “cargos com média salarial acima de 5
    mil” = set_grouping por cargo + add_group_filter avg de salario greater_than 5000. Liga a
    tabela de totais por grupo (uma linha por grupo); o total entra na tabela se faltar."""

    op: Literal["add_group_filter"] = "add_group_filter"
    function: GroupFunction
    of: KeyOrField | None = Field(default=None, description="Campo do total (não vale p/ count).")
    operator: Literal[
        "equals",
        "not_equals",
        "greater_than",
        "less_than",
        "greater_or_equal",
        "less_or_equal",
        "between",
    ]
    values: list[str] = Field(min_length=1, max_length=2, description="1 valor (2 em between).")


class SetGroupOrder(_Op):
    """Ordena os grupos da tabela de totais pelo valor de um total — “departamentos com mais
    gente primeiro” = count, direction desc. Liga a tabela de totais por grupo."""

    op: Literal["set_group_order"] = "set_group_order"
    function: GroupFunction
    of: KeyOrField | None = None
    direction: Literal["asc", "desc"] = "desc"


class AddShare(_Op):
    """Coluna de percentual do total: quanto cada linha representa de um total — “% do salário
    de cada um no departamento” (function sum, of salario, within group) ou no relatório
    (within report). Na tabela de totais por grupo, quanto cada grupo representa do total geral
    (“% de colaboradores de cada departamento” = function count; “% da folha” = sum de
    salario). O total usado entra na tabela se faltar."""

    op: Literal["add_share"] = "add_share"
    function: Literal["sum", "count"] = "sum"
    of: KeyOrField | None = Field(default=None, description="Campo somado (não vale p/ count).")
    within: Literal["group", "report"] = "report"
    label: Title | None = None


class SetPagePerGroup(_Op):
    """Uma página para cada grupo do primeiro nível (ex.: cada departamento numa folha); no
    Excel, uma aba para cada grupo (“uma aba por departamento”). Precisa de agrupamento
    (set_grouping antes) e da lista de registros."""

    op: Literal["set_page_per_group"] = "set_page_per_group"
    on: bool = True


class SetPivot(_Op):
    """Matriz (tabela cruzada, como a tabela dinâmica do Excel): os grupos atuais nas linhas,
    `columns` nas colunas e um total por grupo em cada cruzamento, com a coluna e a linha
    “Total” — “departamentos nas linhas e empresas nas colunas, com a quantidade” = set_grouping
    departamento + set_pivot columns empresa. Mês a mês: um cálculo com format_date(data,
    'aaaa-mm') nas colunas. change=true compara as colunas: depois de cada uma, a variação em %
    sobre a anterior (“folha deste mês x mês passado”). Sem total por grupo, entra a
    quantidade. on=false desfaz a matriz."""

    op: Literal["set_pivot"] = "set_pivot"
    columns: KeyOrField | None = Field(
        default=None, description="O campo cujos valores viram colunas (obrigatório com on)."
    )
    value: str | None = Field(
        default=None, description="Chave do total por grupo em cada cruzamento (padrão: o 1º)."
    )
    change: bool = False
    on: bool = True


class AddSummaryTable(_Op):
    """Uma segunda tabela, só com os totais de cada grupo, depois da lista — “uma aba de resumo
    e outra com os detalhes”: no Excel vira a aba com o título (padrão “Resumo”); na folha, os
    totais depois da lista. Precisa de agrupamento; usa os totais por grupo da tabela (sem
    nenhum, entra a quantidade)."""

    op: Literal["add_summary_table"] = "add_summary_table"
    title: Title | None = Field(default=None, description="Nome da aba / título acima dela.")


class SetDataBars(_Op):
    """Barras de dados: o tamanho de cada número numa barrinha atrás da célula (tela, PDF e
    Excel) — “barras no salário”, “quantidade por departamento com barras”. `columns`: colunas
    numéricas (campo, cálculo, total da tabela de totais ou percentual); lista vazia tira."""

    op: Literal["set_data_bars"] = "set_data_bars"
    columns: list[KeyOrField] = Field(default=[], max_length=10)


class AddHighlight(_Op):
    """Cor conforme o valor da célula de uma coluna — “salários acima de 10 mil em vermelho” =
    column salario, greater_than, ["10000"], color red. A primeira regra que valer pinta."""

    op: Literal["add_highlight"] = "add_highlight"
    column: KeyOrField = Field(description="A coluna (entra na tabela se faltar).")
    operator: Literal[
        "equals",
        "not_equals",
        "greater_than",
        "less_than",
        "greater_or_equal",
        "less_or_equal",
        "between",
        "contains",
        "is_empty",
    ]
    values: list[str] = Field(default=[], max_length=2, description="1 valor (2 em between).")
    color: Literal["red", "green", "amber", "blue"] = "red"


class MakeRecords(_Op):
    """Troca a tabela por fichas: uma por registro (por padrão, uma por página), com o campo de
    título em destaque e os outros como “Nome do campo: valor” — “uma ficha de cada
    colaborador com nome, cargo e salário”."""

    op: Literal["make_records"] = "make_records"
    title: KeyOrField | None = Field(default=None, description="Campo do título (ex.: o nome).")
    fields: list[KeyOrField] = Field(min_length=1, max_length=30)
    page_break_between: bool = True


class AddChart(_Op):
    """Gráfico com os totais de cada grupo do primeiro nível — “gráfico de barras com a
    quantidade de colaboradores por departamento” = set_grouping por departamento + add_chart
    (kind bar, function count). Um ponto (barra, fatia) por grupo; o total por grupo entra na
    tabela se faltar. Se a pessoa quer só os totais (sem a lista de pessoas), set_summary também.
    Por mês, agrupe por um cálculo do mês (ex.: format_date(admissao, 'MM/AAAA'))."""

    op: Literal["add_chart"] = "add_chart"
    kind: Literal["bar", "column", "pie", "line"] = Field(
        default="column",
        description="bar = barras deitadas; column = colunas em pé; pie = pizza; line = linha.",
    )
    function: GroupFunction = "count"
    of: KeyOrField | None = Field(default=None, description="Campo do total (não vale p/ count).")
    title: Title | None = None
    order: Literal["group", "value_desc", "value_asc"] = Field(
        default="group", description="Ordem: a dos grupos, ou do maior/menor valor."
    )
    top: int | None = Field(default=None, ge=1, le=50, description="Só os N primeiros grupos.")
    show_values: bool = True
    placement: Literal["after_table", "before_table"] = "after_table"


# --- Respostas com um número ---------------------------------------------------------------------


class AnswerNumber(_Op):
    """Responde com UM número uma pergunta de quantidade ou valor — “quantos ativos temos
    hoje?”, “qual a média salarial dos ativos?”, “quantos foram admitidos este ano?” — sem mexer
    no relatório. A conta é montada à parte, sobre `table`: as condições vão nas mesmas chamadas,
    com add_filter (e add_calculation para filtrar por um cálculo, ex.: idade), com os caminhos a
    partir de `table`. O RelatAI roda a conta e mostra o número só para a pessoa: você não vê o
    resultado — não escreva valores. Por grupo (“quantos por departamento”) não é aqui: é um
    relatório de totais por grupo (set_summary)."""

    op: Literal["answer_number"] = "answer_number"
    label: Title = Field(
        min_length=1, description="O que o número é, curto (ex.: 'Colaboradores ativos')."
    )
    table: str = Field(description="Tabela contada, como 'schema.tabela' (ex.: os colaboradores).")
    function: Literal["count", "count_distinct", "sum", "avg", "min", "max"] = "count"
    of: FieldPath | None = Field(
        default=None, description="Campo somado/da média/etc., a partir de `table` (não p/ count)."
    )
    columns: list[FieldPath] = Field(
        default=[],
        max_length=10,
        description="Campos para a lista de quem entrou na conta (padrão: o nome).",
    )


# --- Textos e blocos ----------------------------------------------------------------------------


class SetTitle(_Op):
    """Muda o título principal do relatório (o primeiro título do corpo)."""

    op: Literal["set_title"] = "set_title"
    text: Text


class AddText(_Op):
    """Inclui um título ou parágrafo."""

    op: Literal["add_text"] = "add_text"
    area: Area = "body"
    kind: Literal["heading", "paragraph"] = "paragraph"
    level: Literal[1, 2, 3] = Field(default=2, description="Tamanho do título (1 é o maior).")
    text: Text
    align: Align = "left"
    placement: Literal["start", "end", "before_table", "after_table"] = "end"


class UpdateText(_Op):
    """Troca o texto de um título ou parágrafo (pelo número do bloco na área)."""

    op: Literal["update_text"] = "update_text"
    area: Area = "body"
    number: int = Field(ge=1)
    text: Text


class RemoveBlock(_Op):
    """Retira um bloco (título, texto, imagem, número da página…), menos a tabela principal."""

    op: Literal["remove_block"] = "remove_block"
    area: Area = "body"
    number: int = Field(ge=1)


class AddPageNumber(_Op):
    """Mostra o número da página no rodapé."""

    op: Literal["add_page_number"] = "add_page_number"
    align: Align = "right"


# --- Logo da empresa ----------------------------------------------------------------------------


class SetWatermark(_Op):
    """Põe a logo da empresa como marca d'água: clarinha, atrás do conteúdo, no centro de todas
    as páginas (substitui a marca d'água atual). A logo vem do banco do relatório."""

    op: Literal["set_watermark"] = "set_watermark"
    opacity_pct: int = Field(
        default=15,
        ge=3,
        le=60,
        description="Quanto aparece (%): 8 bem clara, 15 clara (padrão), 25 média, 40 forte.",
    )
    width_pct: int = Field(
        default=60, ge=10, le=100, description="Largura em % da área útil da página (padrão 60)."
    )
    company: str | None = Field(
        default=None,
        max_length=120,
        description=(
            "De qual empresa é a logo (o código ou o nome, ex.: '2' ou 'Aurora'), quando o "
            "banco tem uma por empresa; vazio = a primeira."
        ),
    )


class RemoveWatermark(_Op):
    """Retira a marca d'água das páginas."""

    op: Literal["remove_watermark"] = "remove_watermark"


class AddLogo(_Op):
    """Inclui a logo da empresa como imagem no cabeçalho (padrão), no corpo ou no rodapé. A logo
    vem do banco do relatório."""

    op: Literal["add_logo"] = "add_logo"
    area: Area = "header"
    align: Literal["left", "center", "right"] = "left"
    width_pct: int = Field(
        default=20, ge=5, le=100, description="Largura em % da área útil da página (padrão 20)."
    )
    placement: Literal["start", "end"] = Field(
        default="start", description="No começo (padrão) ou no fim da área."
    )
    company: str | None = Field(
        default=None,
        max_length=120,
        description=(
            "De qual empresa é a logo (o código ou o nome, ex.: '2' ou 'Aurora'), quando o "
            "banco tem uma por empresa; vazio = a primeira."
        ),
    )


Operation = Annotated[
    SetBaseTable
    | AddColumn
    | RemoveColumn
    | MoveColumn
    | RenameColumn
    | SetColumnFormat
    | AddFilter
    | RemoveFilter
    | SetFilterLogic
    | SetSort
    | SetGrouping
    | AddTotal
    | RemoveTotal
    | AddCalculation
    | SetPage
    | SetTableStyle
    | SetSummary
    | SetTop
    | AddGroupFilter
    | SetGroupOrder
    | AddShare
    | SetPagePerGroup
    | SetPivot
    | AddSummaryTable
    | SetDataBars
    | AddHighlight
    | MakeRecords
    | AddChart
    | AnswerNumber
    | SetTitle
    | AddText
    | UpdateText
    | RemoveBlock
    | AddPageNumber
    | SetWatermark
    | RemoveWatermark
    | AddLogo,
    Field(discriminator="op"),
]

OPERATION_TYPES: tuple[type[_Op], ...] = (
    SetBaseTable,
    AddColumn,
    RemoveColumn,
    MoveColumn,
    RenameColumn,
    SetColumnFormat,
    AddFilter,
    RemoveFilter,
    SetFilterLogic,
    SetSort,
    SetGrouping,
    AddTotal,
    RemoveTotal,
    AddCalculation,
    SetPage,
    SetTableStyle,
    SetSummary,
    SetTop,
    AddGroupFilter,
    SetGroupOrder,
    AddShare,
    SetPagePerGroup,
    SetPivot,
    AddSummaryTable,
    SetDataBars,
    AddHighlight,
    MakeRecords,
    AddChart,
    AnswerNumber,
    SetTitle,
    AddText,
    UpdateText,
    RemoveBlock,
    AddPageNumber,
    SetWatermark,
    RemoveWatermark,
    AddLogo,
)
OPERATIONS: dict[str, type[_Op]] = {cls.model_fields["op"].default: cls for cls in OPERATION_TYPES}
_ADAPTER: TypeAdapter[Operation] = TypeAdapter(Operation)


class OperationError(Exception):
    """Uma operação que não dá para aplicar; a mensagem volta para a IA (ou para a pessoa)."""

    def __init__(self, message: str, *, index: int | None = None) -> None:
        self.message = message
        self.index = index
        super().__init__(message)

    def __str__(self) -> str:
        return self.message if self.index is None else f"Operação {self.index + 1}: {self.message}"


def parse_operation(name: str, arguments: dict[str, Any]) -> Operation:
    """A chamada de ferramenta da IA (`name` + argumentos) → operação, ou `OperationError`."""
    if name not in OPERATIONS:
        raise OperationError(f"“{name}” não é uma operação conhecida.")
    if "__raw__" in arguments:
        raise OperationError(f"Os argumentos de “{name}” não são um JSON válido.")
    try:
        return _ADAPTER.validate_python({**arguments, "op": name})
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'][1:]) or name}: {error['msg']}"
            for error in exc.errors()
        )
        raise OperationError(f"Argumentos inválidos em “{name}”: {problems}.") from None


# --- Ferramentas para a IA -----------------------------------------------------------------------

# Chaves de JSON Schema que os provedores (Gemini, em especial) nem sempre aceitam.
_DROP = {"title", "default", "discriminator", "additionalProperties"}


def clean_schema(schema: Any, defs: dict[str, Any]) -> Any:
    """Esquema autocontido e simples: sem `$ref`, sem `anyOf` com nulo, sem títulos."""
    if isinstance(schema, list):
        return [clean_schema(item, defs) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        target = defs[schema["$ref"].rsplit("/", 1)[-1]]
        merged = {**target, **{k: v for k, v in schema.items() if k != "$ref"}}
        return clean_schema(merged, defs)
    if isinstance(schema.get("properties"), dict):
        # Os nomes dos argumentos ficam (mesmo um chamado “title”); só os esquemas são limpos.
        rest = {k: v for k, v in schema.items() if k != "properties"}
        cleaned = clean_schema(rest, defs)
        cleaned["properties"] = {k: clean_schema(v, defs) for k, v in schema["properties"].items()}
        return cleaned
    if "anyOf" in schema:
        options = [option for option in schema["anyOf"] if option.get("type") != "null"]
        if len(options) == 1:
            rest = {k: v for k, v in schema.items() if k != "anyOf"}
            return clean_schema({**options[0], **rest}, defs)
    return {key: clean_schema(value, defs) for key, value in schema.items() if key not in _DROP}


def tool_specs() -> list[ToolSpec]:
    """Uma ferramenta por operação (nome = `op`), com os argumentos em JSON Schema."""
    specs: list[ToolSpec] = []
    for cls in OPERATION_TYPES:
        raw = cls.model_json_schema()
        schema = clean_schema(raw, raw.get("$defs", {}))
        schema.pop("$defs", None)
        schema["properties"].pop("op", None)
        schema["required"] = [name for name in schema.get("required", []) if name != "op"]
        if not schema["required"]:
            schema.pop("required")
        specs.append(
            ToolSpec(
                name=cls.model_fields["op"].default,
                description=(cls.__doc__ or "").strip(),
                parameters=schema,
            )
        )
    return specs
