"""O relatório pronto para mostrar: o que a pré-visualização, o PDF e o Excel recebem.

Todo valor sai em duas versões (`Cell`): `text`, já formatado em pt-BR (tela e PDF), e `value`,
o valor original em JSON (Excel, para a célula continuar número ou data de verdade). Texto é
sempre texto: quem desenha escapa, nunca interpreta como HTML.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

Align = Literal["left", "center", "right", "justify"]


class Cell(BaseModel):
    text: str
    value: Any


class Run(BaseModel):
    """Pedaço de texto de um título ou parágrafo, já com os valores preenchidos."""

    text: str
    marks: list[Literal["bold", "italic", "underline"]] = []


class HeadingOut(BaseModel):
    type: Literal["heading"] = "heading"
    level: int
    align: Align
    content: list[Run]


class ParagraphOut(BaseModel):
    type: Literal["paragraph"] = "paragraph"
    align: Align
    content: list[Run]


class PageBreakOut(BaseModel):
    type: Literal["page_break"] = "page_break"


class PageNumberOut(BaseModel):
    """Marcador: o PDF escreve “Página X de Y” aqui."""

    type: Literal["page_number"] = "page_number"
    align: Align


class ImageOut(BaseModel):
    """Imagem da biblioteca: a tela busca em `/images/{image_id}/content`."""

    type: Literal["image"] = "image"
    image_id: str
    width_pct: int
    align: Literal["left", "center", "right"]
    alt: str | None


class HighlightOut(BaseModel):
    operator: str
    value: Any = None
    tone: str


class ColumnOut(BaseModel):
    key: str
    title: str
    align: Align
    width_pct: int | None
    format: str = "text"  # formato das células (o Excel grava número, data… de verdade)
    # As regras de cor da coluna (o Excel grava como formatação condicional) e a barra de dados.
    highlights: list[HighlightOut] = []
    data_bar: bool = False


class TotalOut(BaseModel):
    key: str
    label: str
    cell: Cell
    format: str = "text"
    # A conta e o campo totalizado (o Excel escreve a fórmula na coluna desse campo).
    fn: str | None = None
    of: str | None = None


class RowItem(BaseModel):
    type: Literal["row"] = "row"
    cells: list[Cell]  # na ordem de `columns`
    # Linha de total da matriz (“Total” embaixo de cada coluna): em negrito; no Excel, fórmulas.
    total: bool = False
    # Cor de cada célula pela regra da coluna (“acima de 10 mil em vermelho”); sem regra, nada.
    tones: list[str | None] | None = None


class GroupItem(BaseModel):
    type: Literal["group"] = "group"
    level: int  # 1 = agrupamento de fora
    label: str  # nome do campo (“Departamento”)
    value: Cell  # valor do grupo (“Vendas”; “(em branco)” quando vazio)
    format: str = "text"
    title: str  # “Departamento: Vendas”
    items: list["TableItem"]
    subtotals: list[TotalOut]


TableItem = Annotated[RowItem | GroupItem, Field(discriminator="type")]
GroupItem.model_rebuild()


class TableStyleOut(BaseModel):
    lines: Literal["rows", "grid", "none"]
    striped: bool
    compact: bool


class DataTableOut(BaseModel):
    type: Literal["data_table"] = "data_table"
    dataset: str
    style: TableStyleOut
    columns: list[ColumnOut]
    items: list[TableItem]
    totals: list[TotalOut]
    empty_message: str | None  # preenchido quando não há registros
    shown: int  # registros mostrados
    total: int  # registros que atendem aos filtros
    truncated: bool
    notice: str | None  # “Mostrando 1.000 de 8.123 registros…”
    page_per_group: bool = False  # cada grupo do primeiro nível numa folha (no Excel, numa aba)
    # Tabela de totais por grupo: cada total geral é o da própria coluna (no Excel, a fórmula
    # soma a coluna dos totais dos grupos).
    summary: bool = False


RecordBlock = Annotated[HeadingOut | ParagraphOut | PageBreakOut, Field(discriminator="type")]


class RecordOut(BaseModel):
    content: list[RecordBlock]
    cells: list[Cell] = []  # só no Excel: os campos da ficha, na ordem de `columns`


class RecordSectionOut(BaseModel):
    type: Literal["record_section"] = "record_section"
    dataset: str
    page_break_between: bool
    columns: list[ColumnOut] = []  # só no Excel: os campos que a ficha mostra
    records: list[RecordOut]
    empty_message: str | None
    shown: int
    total: int
    truncated: bool
    notice: str | None


class ChartPointOut(BaseModel):
    label: str  # o grupo (“Vendas”; “(em branco)” quando vazio)
    value: float | None  # para desenhar
    text: str  # o valor formatado (“1.234”, “R$ 5.000,00”)


class ChartOut(BaseModel):
    """Gráfico pronto: um ponto por grupo, já na ordem e cortado (quem desenha só desenha)."""

    type: Literal["chart"] = "chart"
    kind: Literal["bar", "column", "pie", "line"]
    title: str | None
    group_label: str  # o campo do agrupamento (“Departamento”)
    value_label: str  # o total (“Quantidade”)
    format: str
    show_values: bool
    points: list[ChartPointOut]
    notice: str | None  # “Mostrando os 50 primeiros de 80 grupos.”
    # O desenho (ver `charts.py`): a tela e o PDF mostram como imagem, nunca como HTML.
    svg: str = ""


BlockOut = Annotated[
    HeadingOut
    | ParagraphOut
    | PageBreakOut
    | PageNumberOut
    | DataTableOut
    | RecordSectionOut
    | ImageOut
    | ChartOut,
    Field(discriminator="type"),
]


class WatermarkOut(BaseModel):
    """Imagem clarinha no centro de todas as páginas (a tela busca como as outras imagens)."""

    image_id: str
    opacity_pct: int
    width_pct: int


class PageOut(BaseModel):
    size: str
    output: str = "a4"  # "a4" (folhas) ou "excel" (planilha)
    orientation: str
    margins_mm: tuple[float, float, float, float]
    font_size: int = 9  # pt das tabelas; o resto acompanha
    watermark: WatermarkOut | None = None


class ParameterValueOut(BaseModel):
    key: str
    label: str
    text: str  # resposta formatada (rótulo da opção, data em DD/MM/AAAA…)
    value: Any


class QueryDebugOut(BaseModel):
    kind: str  # detail | group_totals_<nível> | report_totals
    sql: str  # no dialeto do banco, com marcadores
    params: list[dict[str, Any]]  # [{name, value}] com os valores usados nesta execução
    duration_ms: float | None


class DatasetDebugOut(BaseModel):
    dataset: str
    data_source: str
    dialect: str
    queries: list[QueryDebugOut]
    rows_fetched: int
    total_rows: int
    truncated: bool
    row_limit: int


class ReportRefOut(BaseModel):
    """Relatório salvo que foi rodado (ausente na pré-visualização de documento não salvo)."""

    id: str
    name: str
    version: int


class RenderedReport(BaseModel):
    schema_version: Literal[1] = 1
    generated_at: str  # data e hora de geração, horário de Brasília (ISO)
    page: PageOut
    parameters: list[ParameterValueOut]
    header: list[BlockOut]
    body: list[BlockOut]
    footer: list[BlockOut]
    report: ReportRefOut | None = None
    # Modo desenvolvedor (permissão query:debug): o que rodou em cada banco.
    debug: list[DatasetDebugOut] | None = None
