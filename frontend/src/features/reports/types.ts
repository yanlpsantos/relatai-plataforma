import type { TableStyle } from './table-style'

export interface UserRef {
  id: string
  name: string
}

export interface SourceRef {
  id: string
  name: string
}

export interface CategoryRef {
  id: string
  name: string
  /** Numa subcategoria (Documentos), a categoria dela (Colaborador). */
  parent: { id: string; name: string } | null
}

/** Subcategoria (Colaborador › Documentos), com quantos relatórios em uso há nela. */
export interface Subcategory {
  id: string
  name: string
  report_count: number
}

/** Pasta de relatórios (Cadastros, Colaborador…); `report_count` conta só os que estão direto nela. */
export interface ReportCategory extends Subcategory {
  subcategories: Subcategory[]
}

export interface CategoriesOverview {
  /** Na ordem do menu. */
  categories: ReportCategory[]
}

export interface ReportSummary {
  id: string
  /** 1 a 999, único na organização (mostrado como 001). */
  code: number
  name: string
  description: string | null
  /** Sem categoria: null. */
  category: CategoryRef | null
  current_version: number
  created_at: string
  updated_at: string
  updated_by: UserRef | null
  /** A versão atual tinha problemas no catálogo quando foi salva. */
  needs_attention: boolean
  data_sources: SourceRef[]
  archived_at: string | null
}

export interface Issue {
  path: string
  message: string
}

export interface VersionInfo {
  number: number
  source: 'user' | 'restore' | 'duplicate' | 'copilot'
  restored_from: number | null
  note: string | null
  problem_count: number
  created_at: string
  created_by: UserRef | null
}

export interface Change {
  area: 'page' | 'parameters' | 'data' | 'layout'
  message: string
}

export interface Comparison {
  from_version: number
  to_version: number
  /** Em linguagem simples. */
  summary: Change[]
  /** Cada valor que mudou, com o caminho no documento. */
  technical: { path: string; before: unknown; after: unknown }[]
}

export interface ReportDetail extends ReportSummary {
  version: VersionInfo
  definition: Record<string, unknown>
  /** Conferência contra o catálogo de agora: com erros, o relatório não roda. */
  errors: Issue[]
  warnings: Issue[]
}

export type ParameterType = 'text' | 'integer' | 'decimal' | 'date' | 'datetime' | 'time' | 'boolean'
export type Scalar = string | number | boolean

export interface ParameterOption {
  value: string | number
  label: string
}

/** Pergunta feita antes de rodar. Valores no formato da API (datas AAAA-MM-DD, números com ponto). */
export interface Question {
  key: string
  label: string
  type: ParameterType
  required: boolean
  multiple: boolean
  options: ParameterOption[] | null
  default: Scalar | Scalar[] | null
  /** Padrão que acompanha o calendário ("previous_month_start"…), quando o relatório tem. */
  relative_default?: string | null
  /** Tem a lupa: dá para escolher registros do banco do relatório. */
  lookup?: boolean
}

/** Uma página da pesquisa de registros (a lupa de uma pergunta). */
export interface LookupPage {
  /** O campo pesquisado (“Matrícula”). */
  value_title: string
  /** O campo que descreve cada registro (“Nome completo”), se houver. */
  label_title: string | null
  items: { value: string | number; label: string | null }[]
  has_more: boolean
}

/** Busca uma página de registros para a pergunta `key` (`search` acha pelo valor ou pelo nome). */
export type Lookup = (key: string, search: string, offset: number) => Promise<LookupPage>

// --- Relatório pronto (RenderedReport) ---------------------------------------------------------

export type Align = 'left' | 'center' | 'right' | 'justify'

export interface Cell {
  text: string
  value: unknown
}

export interface TextRun {
  text: string
  marks: ('bold' | 'italic' | 'underline')[]
}

export interface HeadingOut {
  type: 'heading'
  level: number
  align: Align
  content: TextRun[]
}

export interface ParagraphOut {
  type: 'paragraph'
  align: Align
  content: TextRun[]
}

export interface PageBreakOut {
  type: 'page_break'
}

export interface PageNumberOut {
  type: 'page_number'
  align: Align
}

export interface ColumnOut {
  key: string
  title: string
  align: Align
  width_pct: number | null
  /** Formato das células (o Excel grava número, data… de verdade). */
  format?: string
  /** O tamanho do número numa barrinha atrás da célula. */
  data_bar?: boolean
}

export interface TotalOut {
  key: string
  label: string
  cell: Cell
}

export interface RowItem {
  type: 'row'
  cells: Cell[]
  /** Cor de cada célula pela regra da coluna (“acima de 10 mil em vermelho”). */
  tones?: (Tone | null)[] | null
  /** Linha de total da matriz (“Total” embaixo de cada coluna). */
  total?: boolean
}

export type Tone = 'red' | 'green' | 'amber' | 'blue'

export interface GroupItem {
  type: 'group'
  level: number
  label: string
  value: Cell
  title: string
  items: TableItem[]
  subtotals: TotalOut[]
}

export type TableItem = RowItem | GroupItem

interface DatasetBlock {
  dataset: string
  empty_message: string | null
  shown: number
  total: number
  truncated: boolean
  notice: string | null
}

export interface DataTableOut extends DatasetBlock {
  type: 'data_table'
  style: TableStyle
  columns: ColumnOut[]
  items: TableItem[]
  totals: TotalOut[]
  /** Cada grupo do primeiro nível começa uma folha. */
  page_per_group?: boolean
  /** Tabela de totais por grupo. */
  summary?: boolean
}

export type RecordBlock = HeadingOut | ParagraphOut | PageBreakOut

export interface RecordSectionOut extends DatasetBlock {
  type: 'record_section'
  page_break_between: boolean
  records: { content: RecordBlock[] }[]
}

export interface ImageOut {
  type: 'image'
  image_id: string
  width_pct: number
  align: 'left' | 'center' | 'right'
  alt: string | null
}

export interface ChartOut {
  type: 'chart'
  kind: 'bar' | 'column' | 'pie' | 'line'
  title: string | null
  group_label: string
  value_label: string
  format: string
  show_values: boolean
  points: { label: string; value: number | null; text: string }[]
  notice: string | null
  /** O desenho pronto (SVG), mostrado como imagem — nunca como HTML. */
  svg: string
}

export type BlockOut = HeadingOut | ParagraphOut | PageBreakOut | PageNumberOut | DataTableOut | RecordSectionOut | ImageOut | ChartOut

export interface QueryDebug {
  kind: string
  sql: string
  params: { name: string; value: unknown }[]
  duration_ms: number | null
}

/** `/reports/sql`: as consultas de um conjunto de dados, sem executar. Parâmetros do relatório
 * aparecem como marcadores `p_<chave>` com valor `null`. */
export interface GeneratedSql {
  dataset: string
  data_source: string
  dialect: string
  queries: { kind: string; sql: string; params: { name: string; value: unknown }[] }[]
}

export interface DatasetDebug {
  dataset: string
  data_source: string
  dialect: string
  queries: QueryDebug[]
  rows_fetched: number
  total_rows: number
  truncated: boolean
  row_limit: number
}

export interface RenderedReport {
  schema_version: 1
  generated_at: string
  page: {
    size: string
    /** "a4" (folhas) ou "excel" (planilha: a tabela numa grade, sem folhas). */
    output?: 'a4' | 'excel'
    /** Tamanho da letra (pt, como no Word; padrão 9): o das tabelas; o resto acompanha. */
    font_size?: number
    orientation: 'portrait' | 'landscape'
    margins_mm: [number, number, number, number]
    /** Imagem clarinha no centro de todas as páginas. */
    watermark?: { image_id: string; opacity_pct: number; width_pct: number } | null
  }
  parameters: { key: string; label: string; text: string; value: unknown }[]
  header: BlockOut[]
  body: BlockOut[]
  footer: BlockOut[]
  report: { id: string; name: string; version: number } | null
  debug: DatasetDebug[] | null
}

export interface RunInput {
  values?: Record<string, unknown>
  version?: number
  debug?: boolean
}
