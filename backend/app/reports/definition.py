"""`ReportDefinition` v1: o documento de um relatório.

Duas metades: **dados** (o que buscar) e **layout** (como mostrar). O editor visual, o Copilot e o
motor de consultas falam este formato; nada aqui é SQL ou HTML. Tudo é lista fechada: tipos de
bloco, operadores, funções de cálculo, formatos. O que não está na lista é recusado.

Referências ao banco são **técnicas** (schema/tabela/coluna), resolvidas pelo catálogo: renomear
o nome amigável não quebra relatórios. Tabelas além da principal entram por **junções** que seguem
as ligações do catálogo (sempre muitos-para-um, então nunca multiplicam linhas).

Esta camada só confere a estrutura; a conferência contra o catálogo fica em `validation.py`.
"""

import uuid
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

SCHEMA_VERSION: Literal[1] = 1

# Chaves internas do documento (conjuntos, junções, campos, parâmetros): curtas e previsíveis.
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Label = Annotated[str, Field(min_length=1, max_length=120)]
ROOT = "root"

LogicalType = Literal["text", "integer", "decimal", "date", "datetime", "time", "boolean"]
Operator = Literal[
    "equals",
    "not_equals",
    "greater_than",
    "less_than",
    "greater_or_equal",
    "less_or_equal",
    "contains",
    "starts_with",
    "ends_with",
    "is_empty",
    "is_not_empty",
    "between",
    "in_list",
]
Format = Literal[
    "text",
    "integer",
    "decimal",
    "currency_brl",
    "percent",
    "date",
    "datetime",
    "time",
    "cpf",
    "cnpj",
    "yes_no",
]
Function = Literal[
    "add",
    "subtract",
    "multiply",
    "divide",
    "round",
    "coalesce",
    "concat",
    "upper",
    "lower",
    "trim",
    "today",
    "year",
    "month",
    "day",
    "add_years",
    "add_months",
    "next_anniversary",
    "interval_text",
    "add_days",
    "weekday_name",
    "month_name",
    "format_date",
    "days_between",
    "months_between",
    "years_between",
    # Condição: if(condição, se sim, se não); as condições só valem dentro do if.
    "if",
    "eq",
    "ne",
    "gt",
    "lt",
    "ge",
    "le",
    "and",
    "or",
    "not",
    "is_empty",
    # Números e textos.
    "abs",
    "left",
    "right",
    "length",
    "first_word",
    "last_word",
    "text_before",
    "text_after",
    "remove_accents",
    "replace",
]
# Funções que dão uma condição (verdadeiro/falso): só servem dentro do `if`.
CONDITION_FUNCTIONS = frozenset(
    {"eq", "ne", "gt", "lt", "ge", "le", "and", "or", "not", "is_empty"}
)
Align = Literal["left", "center", "right", "justify"]

MAX_FILTER_DEPTH = 5
MAX_FILTER_CONDITIONS = 50
MAX_LIST_VALUES = 1000
MAX_EXPRESSION_DEPTH = 16
MAX_TOP = 1000  # “só os N primeiros”: até o teto da pré-visualização
# Os jeitos de escrever uma data (`format_date`): “mês” é o nome do mês, em minúsculas.
# "aaaa-mm" (2026-03): o mês em ordem certa (para agrupar ou fazer colunas mês a mês).
DATE_PATTERNS = (
    "dd/mm",
    "mm/aaaa",
    "dd/mm/aaaa",
    "mês de aaaa",
    "dd de mês",
    "dd de mês de aaaa",
    "aaaa-mm",
)
MAX_ROWS = 50_000
# O padrão de linhas por conjunto até out/2026; ficou gravado nas versões salvas (imutáveis).
OLD_DEFAULT_ROWS = 5000


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Referências -------------------------------------------------------------------------------


class TableRef(_Model):
    schema_: Name = Field(alias="schema")
    table: Name

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class FieldRef(_Model):
    """Coluna da tabela principal (`root`) ou de uma junção do conjunto (pela chave)."""

    table: Key
    column: Name


class Join(_Model):
    """Segue uma ligação do catálogo: de `source` (root ou outra junção) para `table`.

    `via` são os campos de `source` usados pela ligação (ex.: `["manager_id"]` para o gestor).
    """

    key: Key
    source: Key = ROOT
    via: list[Name] = Field(min_length=1, max_length=10)
    table: TableRef


# --- Cálculos (AST fechada) --------------------------------------------------------------------


class FieldExpr(_Model):
    field: FieldRef


class ValueExpr(_Model):
    value: str | int | float | bool


class ParamExpr(_Model):
    param: Key


class FunctionExpr(_Model):
    fn: Function
    args: list["Expr"] = Field(default=[], max_length=10)


def _expr_kind(value: Any) -> str | None:
    if isinstance(value, dict):
        for kind in ("fn", "field", "value", "param"):
            if kind in value:
                return kind
    if isinstance(value, BaseModel):
        return {
            FunctionExpr: "fn",
            FieldExpr: "field",
            ValueExpr: "value",
            ParamExpr: "param",
        }.get(type(value))
    return None


Expr = Annotated[
    Annotated[FunctionExpr, Tag("fn")]
    | Annotated[FieldExpr, Tag("field")]
    | Annotated[ValueExpr, Tag("value")]
    | Annotated[ParamExpr, Tag("param")],
    Discriminator(_expr_kind),
]
FunctionExpr.model_rebuild()


class CalculatedField(_Model):
    key: Key
    label: Label | None = None
    expr: Expr
    format: Format | None = None


RelativeDateKind = Literal[
    "today",
    "month_start",
    "month_end",
    "previous_month_start",
    "previous_month_end",
    "year_start",
    "year_end",
    "previous_year_start",
    "previous_year_end",
]
MAX_RELATIVE_DAYS = 36_600  # cem anos


class RelativeDate(_Model):
    """Data que acompanha o calendário (ex.: primeiro dia do mês atual; hoje − 90 dias), em
    Brasília, calculada no dia em que o relatório roda — numa resposta padrão ou num filtro."""

    relative: RelativeDateKind
    days: int = Field(default=0, ge=-MAX_RELATIVE_DAYS, le=MAX_RELATIVE_DAYS)


def relative_date(kind: str, today: date, days: int = 0) -> date:
    """O dia de `kind` (“month_start”…) em relação a `today`, mais `days` dias."""
    first_of_month = today.replace(day=1)
    next_month = (first_of_month + timedelta(days=32)).replace(day=1)
    previous_month_end = first_of_month - timedelta(days=1)
    day = {
        "today": today,
        "month_start": first_of_month,
        "month_end": next_month - timedelta(days=1),
        "previous_month_start": previous_month_end.replace(day=1),
        "previous_month_end": previous_month_end,
        "year_start": date(today.year, 1, 1),
        "year_end": date(today.year, 12, 31),
        "previous_year_start": date(today.year - 1, 1, 1),
        "previous_year_end": date(today.year - 1, 12, 31),
    }[kind]
    return day + timedelta(days=days)


# --- Filtros -----------------------------------------------------------------------------------

Scalar = str | int | float | bool


class Condition(_Model):
    """Em um campo (`field`) ou num cálculo do conjunto (`calc`, pela chave — ex.: a idade, os
    dias até o aniversário), nunca os dois.

    `value` (fixo) ou `param` (perguntado na hora de rodar), nunca os dois. `between` usa dois
    valores (ou dois parâmetros); `in_list`, uma lista (ou um parâmetro de múltipla escolha);
    `is_empty`/`is_not_empty`, nenhum.
    """

    type: Literal["condition"] = "condition"
    field: FieldRef | None = None
    calc: Key | None = None
    operator: Operator
    # Datas podem ser relativas (“hoje − 90 dias”, “início do ano passado”): o filtro acompanha o
    # dia em que o relatório roda.
    value: Scalar | RelativeDate | list[Scalar | RelativeDate] | None = None
    param: Key | list[Key] | None = None

    @model_validator(mode="after")
    def _one_source(self) -> "Condition":
        if (self.field is None) == (self.calc is None):
            raise ValueError("Informe o campo ou o cálculo do filtro (um dos dois).")
        if self.value is not None and self.param is not None:
            raise ValueError("Use um valor fixo ou um parâmetro, não os dois.")
        return self


class FilterGroup(_Model):
    type: Literal["group"] = "group"
    op: Literal["and", "or"] = "and"
    items: list["FilterNode"] = Field(min_length=1, max_length=MAX_FILTER_CONDITIONS)


FilterNode = Annotated[Condition | FilterGroup, Field(discriminator="type")]
FilterGroup.model_rebuild()


# --- Conjunto de dados -------------------------------------------------------------------------


class DatasetField(_Model):
    key: Key
    ref: FieldRef
    label: Label | None = None  # título próprio; senão, o nome amigável do campo
    format: Format | None = None


class SortItem(_Model):
    key: Key  # campo ou cálculo do conjunto
    dir: Literal["asc", "desc"] = "asc"


class Aggregate(_Model):
    key: Key
    fn: Literal["count", "count_distinct", "sum", "avg", "min", "max"]
    of: Key | None = None  # campo ou cálculo; `count` sem `of` conta registros
    scope: Literal["group", "report", "both"] = "both"
    label: Label | None = None
    format: Format | None = None


class Dataset(_Model):
    key: Key
    source_id: uuid.UUID
    root: TableRef
    joins: list[Join] = Field(default=[], max_length=20)
    # Pode ficar vazio só com cálculos (ex.: totais por um cálculo); a validação confere.
    fields: list[DatasetField] = Field(default=[], max_length=200)
    calculated: list[CalculatedField] = Field(default=[], max_length=50)
    filter: FilterGroup | None = None
    sort: list[SortItem] = Field(default=[], max_length=10)
    group_by: list[Key] = Field(default=[], max_length=5)
    aggregates: list[Aggregate] = Field(default=[], max_length=30)
    limit: int = Field(default=MAX_ROWS, ge=1, le=MAX_ROWS)

    @field_validator("limit")
    @classmethod
    def _old_default(cls, value: int) -> int:
        # Nenhuma tela escolhe o limite: 5.000 é o padrão antigo, que vale como o de agora.
        return MAX_ROWS if value == OLD_DEFAULT_ROWS else value


class ParameterOption(_Model):
    value: str | int = Field(union_mode="left_to_right")
    label: Label


class Parameter(_Model):
    key: Key
    label: Label
    type: LogicalType
    required: bool = True
    multiple: bool = False  # lista de valores (para "está na lista")
    default: RelativeDate | Scalar | list[Scalar] | None = None
    # Lista fechada: a pessoa vê o rótulo ("Ativo"), o banco recebe o valor ("ACTIVE").
    # Até 500: o mesmo limite da lista de valores vinda do banco.
    options: list[ParameterOption] | None = Field(default=None, min_length=1, max_length=500)


class DataSpec(_Model):
    datasets: list[Dataset] = Field(min_length=1, max_length=5)
    parameters: list[Parameter] = Field(default=[], max_length=20)


# --- Layout ------------------------------------------------------------------------------------


class TextInline(_Model):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=5000)
    marks: list[Literal["bold", "italic", "underline"]] = Field(default=[], max_length=3)


class FieldInline(_Model):
    """Valor de um registro: só dentro de uma ficha (`record_section`) do mesmo conjunto."""

    type: Literal["field"]
    dataset: Key
    key: Key
    format: Format | None = None


class AggregateInline(_Model):
    """Total do relatório (escopo `report` ou `both`), em qualquer lugar."""

    type: Literal["aggregate"]
    dataset: Key
    key: Key
    format: Format | None = None


class ParameterInline(_Model):
    type: Literal["parameter"]
    key: Key
    format: Format | None = None


class CurrentDateInline(_Model):
    type: Literal["current_date"]
    format: Literal["date", "datetime"] = "date"


Inline = Annotated[
    TextInline | FieldInline | AggregateInline | ParameterInline | CurrentDateInline,
    Field(discriminator="type"),
]
InlineContent = Annotated[list[Inline], Field(max_length=200)]


class HeadingBlock(_Model):
    type: Literal["heading"]
    level: Literal[1, 2, 3] = 1
    content: InlineContent
    align: Align = "left"


class ParagraphBlock(_Model):
    type: Literal["paragraph"]
    content: InlineContent
    align: Align = "left"


Tone = Literal["red", "green", "amber", "blue"]


class Highlight(_Model):
    """Cor conforme o valor da célula (“salários acima de 10 mil em vermelho”): a primeira regra
    que valer pinta a célula."""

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
    value: Scalar | list[Scalar] | None = None
    tone: Tone = "red"


class TableColumn(_Model):
    key: Key  # campo ou cálculo do conjunto
    title: Label | None = None
    width_pct: int | None = Field(default=None, ge=1, le=100)
    align: Align | None = None
    format: Format | None = None
    highlights: list[Highlight] = Field(default=[], max_length=5)


class TableStyle(_Model):
    """Aparência da tabela: poucas opções prontas (sem cores nem fontes livres)."""

    lines: Literal["rows", "grid", "none"] = "rows"  # entre as linhas, grade, nenhuma
    striped: bool = False  # linhas alternadas em cinza
    compact: bool = False  # letra menor e menos espaço: mais linhas por página


class DataTableBlock(_Model):
    """Tabela que cresce com os registros; com agrupamento, faixas de grupo e subtotais."""

    type: Literal["data_table"]
    dataset: Key
    # Vazio só na tabela de totais por grupo (`summary`), que não lista registros.
    columns: list[TableColumn] = Field(default=[], max_length=50)
    group_subtotals: list[Key] = Field(default=[], max_length=10)  # totais `group`/`both`
    totals: list[Key] = Field(default=[], max_length=10)  # totais `report`/`both`
    empty_message: Label | None = None
    style: TableStyle = TableStyle()
    # Só os totais de cada grupo: uma linha por grupo (os campos do agrupamento e os subtotais),
    # sem a lista de registros — “quantos por departamento”, “admissões por mês”.
    summary: bool = False
    # Só os N primeiros, pela ordem do relatório (“os 10 maiores salários”); na tabela de totais,
    # os N primeiros grupos. Os totais passam a contar só o que aparece.
    top: int | None = Field(default=None, ge=1, le=MAX_TOP)
    # Só na tabela de totais: os grupos que aparecem (“cargos com média acima de 5 mil”) e a
    # ordem deles por um total (“departamentos com mais gente primeiro”).
    group_filter: list["GroupCondition"] = Field(default=[], max_length=10)
    group_order: "GroupOrder | None" = None
    # Colunas de percentual do total (“% do salário no departamento”), depois das outras.
    shares: list["ShareColumn"] = Field(default=[], max_length=10)
    # Uma página para cada grupo do primeiro nível (ex.: cada departamento numa folha); no
    # Excel, uma aba para cada grupo.
    page_per_group: bool = False
    # Barras de dados (o tamanho do número numa barrinha atrás da célula): as colunas, pela
    # chave (campo, cálculo, total da tabela de totais ou percentual).
    bars: list[Key] = Field(default=[], max_length=10)
    # Matriz (tabela cruzada), na tabela de totais: o último agrupamento vira colunas (“meses nas
    # colunas”, “empresas nas colunas”), com o total `pivot_value` (um dos `group_subtotals`; o
    # primeiro, se vazio) em cada cruzamento, a coluna “Total” de cada linha e a linha “Total”.
    pivot: bool = False
    pivot_value: Key | None = None
    # Comparar colunas (“este mês x mês passado”): depois de cada coluna da matriz, a partir da
    # segunda, a variação em % sobre a anterior.
    pivot_change: bool = False


class ShareColumn(_Model):
    """Quanto cada linha representa de um total, em %: a parte de `total` (um total de soma ou
    quantidade) na linha — ou no grupo, na tabela de totais — dividida pelo mesmo total no grupo
    (`within: group`) ou no relatório inteiro (`report`)."""

    key: Key
    label: Label | None = None
    total: Key
    within: Literal["group", "report"] = "report"


class GroupCondition(_Model):
    """Condição num total por grupo (`key`, um dos `group_subtotals`)."""

    key: Key
    operator: Literal[
        "equals",
        "not_equals",
        "greater_than",
        "less_than",
        "greater_or_equal",
        "less_or_equal",
        "between",
    ]
    value: int | float | str | list[int | float | str]


class GroupOrder(_Model):
    """Ordem dos grupos pelo valor de um total (`key`, um dos `group_subtotals`)."""

    key: Key
    dir: Literal["asc", "desc"] = "desc"


DataTableBlock.model_rebuild()


class PageBreakBlock(_Model):
    type: Literal["page_break"]


class PageNumberBlock(_Model):
    type: Literal["page_number"]
    align: Align = "right"


class ImageBlock(_Model):
    """Imagem da biblioteca da organização (logo, figura), no cabeçalho, no corpo ou no rodapé."""

    type: Literal["image"]
    image_id: uuid.UUID
    width_pct: int = Field(default=30, ge=5, le=100)  # da largura útil da página
    align: Literal["left", "center", "right"] = "left"
    alt: Label | None = None  # descrição (leitores de tela)


class RecordSectionBlock(_Model):
    """Ficha: repete o conteúdo para cada registro do conjunto."""

    type: Literal["record_section"]
    dataset: Key
    content: list[
        Annotated[HeadingBlock | ParagraphBlock | PageBreakBlock, Field(discriminator="type")]
    ] = Field(min_length=1, max_length=100)
    page_break_between: bool = False


MAX_CHART_ITEMS = 50
ChartKind = Literal["bar", "column", "pie", "line"]


class ChartBlock(_Model):
    """Gráfico com os totais de cada grupo do primeiro nível do conjunto (“quantidade de
    colaboradores por departamento”): uma barra, fatia ou ponto por grupo, com o valor de `value`
    (um total por grupo — `group_subtotals` de escopo group/both). No Excel, vira a tabela dos
    valores com o gráfico do próprio Excel."""

    type: Literal["chart"]
    dataset: Key
    kind: ChartKind = "column"  # bar = barras deitadas; column = em pé; pie = pizza; line = linha
    value: Key
    title: Label | None = None
    # Ordem: a dos grupos (alfabética, ou a do agrupamento) ou pelo valor.
    order: Literal["group", "value_desc", "value_asc"] = "group"
    top: int | None = Field(default=None, ge=1, le=MAX_CHART_ITEMS)  # só os N primeiros
    show_values: bool = True  # o número em cada barra/fatia/ponto


Block = Annotated[
    HeadingBlock
    | ParagraphBlock
    | DataTableBlock
    | RecordSectionBlock
    | PageBreakBlock
    | PageNumberBlock
    | ImageBlock
    | ChartBlock,
    Field(discriminator="type"),
]


class Layout(_Model):
    header: list[Block] = Field(default=[], max_length=50)
    body: list[Block] = Field(min_length=1, max_length=200)
    footer: list[Block] = Field(default=[], max_length=50)


class Watermark(_Model):
    """Imagem da biblioteca (em geral a logo da empresa) clarinha atrás do conteúdo, no centro de
    todas as páginas."""

    image_id: uuid.UUID
    opacity_pct: int = Field(default=15, ge=3, le=60)  # quanto aparece (100 = imagem normal)
    width_pct: int = Field(default=60, ge=10, le=100)  # da largura útil da página


# Tamanho da letra (pt, como no Word): o das tabelas; títulos e textos acompanham na proporção.
FONT_SIZE_DEFAULT = 9
FONT_SIZES = (7, 8, 9, 10, 11, 12, 14, 16, 18)


class PageSettings(_Model):
    size: Literal["A4"] = "A4"
    # Para que o relatório é feito: a folha A4 (tela e PDF) ou uma planilha do Excel (a tabela
    # numa grade com rolagem, sem folhas; o arquivo principal é o Excel).
    output: Literal["a4", "excel"] = "a4"
    orientation: Literal["portrait", "landscape"] = "portrait"
    # topo, direita, base, esquerda
    margins_mm: tuple[float, float, float, float] = (20, 15, 20, 15)
    font_size: int = Field(default=FONT_SIZE_DEFAULT, ge=6, le=24)
    watermark: Watermark | None = None

    @model_validator(mode="after")
    def _margins(self) -> "PageSettings":
        if any(margin < 0 or margin > 50 for margin in self.margins_mm):
            raise ValueError("As margens vão de 0 a 50 mm.")
        return self


class ReportDefinition(_Model):
    schema_version: Literal[1] = SCHEMA_VERSION
    page: PageSettings = PageSettings()
    data: DataSpec
    layout: Layout
