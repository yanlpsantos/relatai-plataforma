/**
 * O documento do relatório (ReportDefinition v1) é a fonte da verdade do editor: a folha é
 * desenhada a partir dele e cada ação devolve um documento novo (sem mutar o anterior, para o
 * desfazer). O que o editor ainda não sabe mostrar (filtros, totais…) passa intacto.
 */

import type { TableStyle } from '@/features/reports/table-style'

import { refitWidths } from './appearance'
import type { Expr } from './calculations'
import type { FilterGroup, Parameter } from './filters'

export const ROOT = 'root'
export const MAX_COLUMNS = 50
const KEY_MAX = 40
const LABEL_MAX = 120

export interface TableRef {
  schema: string
  table: string
}

export interface FieldRef {
  table: string
  column: string
}

export interface Join {
  key: string
  source: string
  via: string[]
  table: TableRef
}

export interface DatasetField {
  key: string
  ref: FieldRef
  label?: string | null
  format?: unknown
}

export interface CalculatedField {
  key: string
  label?: string | null
  expr: Expr
  format?: Format | null
}

export type AggregateFn = 'count' | 'count_distinct' | 'sum' | 'avg' | 'min' | 'max'

export interface Aggregate {
  key: string
  fn: AggregateFn
  of?: string | null
  scope?: 'group' | 'report' | 'both'
  label?: string | null
  format?: Format | null
}

export type Format =
  | 'text'
  | 'integer'
  | 'decimal'
  | 'currency_brl'
  | 'percent'
  | 'date'
  | 'datetime'
  | 'time'
  | 'cpf'
  | 'cnpj'
  | 'yes_no'

export interface Dataset {
  key: string
  source_id: string
  /** A tabela base: cada linha do relatório é um registro dela. Nula até a pessoa escolher. */
  root: TableRef | null
  joins?: Join[]
  fields: DatasetField[]
  calculated?: CalculatedField[]
  filter?: FilterGroup | null
  sort?: { key: string; dir?: 'asc' | 'desc' }[]
  group_by?: string[]
  aggregates?: Aggregate[]
  [other: string]: unknown
}

export type Mark = 'bold' | 'italic' | 'underline'

export type Inline =
  | { type: 'text'; text: string; marks?: Mark[] }
  | { type: 'field' | 'aggregate'; dataset: string; key: string; format?: Format | null }
  | { type: 'parameter'; key: string; format?: Format | null }
  | { type: 'current_date'; format?: 'date' | 'datetime' }

export interface TableColumn {
  key: string
  title?: string | null
  format?: Format | null
  /** Da largura da tabela; sem valor, automática. */
  width_pct?: number | null
  /** Sem valor: números à direita, o resto à esquerda. */
  align?: Align | null
  /** Cor conforme o valor (“acima de 10 mil em vermelho”): a primeira regra que valer. */
  highlights?: Highlight[]
  [other: string]: unknown
}

export interface DataTableBlock {
  type: 'data_table'
  dataset: string
  columns: TableColumn[]
  group_subtotals?: string[]
  totals?: string[]
  empty_message?: string | null
  style?: TableStyle
  /** Só os totais de cada grupo: uma linha por grupo, sem a lista de registros. */
  summary?: boolean
  /** Só os N primeiros, pela ordem (na tabela de totais, os N primeiros grupos). */
  top?: number | null
  /** Só na tabela de totais: os grupos que aparecem e a ordem deles por um total. */
  group_filter?: GroupCondition[]
  group_order?: { key: string; dir: 'asc' | 'desc' } | null
  /** Colunas de % do total (a parte da linha/grupo sobre o total do grupo ou do relatório). */
  shares?: ShareColumn[]
  /** Cada grupo do primeiro nível começa uma folha (no Excel, uma aba). */
  page_per_group?: boolean
  /** Barras de dados (o tamanho do número numa barrinha atrás da célula): as colunas. */
  bars?: string[]
  /** Matriz (tabela cruzada), na tabela de totais: o último agrupamento vira colunas. */
  pivot?: boolean
  /** O total em cada cruzamento da matriz (um dos `group_subtotals`; padrão: o primeiro). */
  pivot_value?: string | null
  /** Depois de cada coluna da matriz (a partir da 2ª), a variação em % sobre a anterior. */
  pivot_change?: boolean
}

export type Tone = 'red' | 'green' | 'amber' | 'blue'
export type HighlightOperator = 'equals' | 'not_equals' | 'greater_than' | 'less_than' | 'greater_or_equal' | 'less_or_equal' | 'between' | 'contains' | 'is_empty'

export interface Highlight {
  operator: HighlightOperator
  value?: string | number | boolean | (string | number)[] | null
  tone: Tone
}

export interface ShareColumn {
  key: string
  label?: string | null
  /** Um total de soma (ou de quantidade, na tabela de totais por grupo). */
  total: string
  within?: 'group' | 'report'
}

export type GroupOperator = 'equals' | 'not_equals' | 'greater_than' | 'less_than' | 'greater_or_equal' | 'less_or_equal' | 'between'

export interface GroupCondition {
  key: string
  operator: GroupOperator
  value: number | number[] | string | string[]
}

export type Align = 'left' | 'center' | 'right' | 'justify'

export type TextBlock =
  | { type: 'heading'; level?: 1 | 2 | 3; content: Inline[]; align?: Align }
  | { type: 'paragraph'; content: Inline[]; align?: Align }

export interface ImageBlock {
  type: 'image'
  image_id: string
  width_pct?: number
  align?: 'left' | 'center' | 'right'
  alt?: string | null
}

export interface RecordSectionBlock {
  type: 'record_section'
  dataset: string
  /** Títulos, textos (com campos do registro) e quebras de página. */
  content: (TextBlock | { type: 'page_break' })[]
  page_break_between?: boolean
}

export type ChartKind = 'bar' | 'column' | 'pie' | 'line'
export type ChartOrder = 'group' | 'value_desc' | 'value_asc'

/** Gráfico com os totais de cada grupo do primeiro nível (`value`: um total por grupo). */
export interface ChartBlock {
  type: 'chart'
  dataset: string
  kind?: ChartKind
  value: string
  title?: string | null
  order?: ChartOrder
  top?: number | null
  show_values?: boolean
}

export type Block =
  | TextBlock
  | DataTableBlock
  | RecordSectionBlock
  | { type: 'page_break' }
  | { type: 'page_number'; align?: Align }
  | ImageBlock
  | ChartBlock

/** Imagem clarinha no centro de todas as páginas (em geral a logo da empresa). */
export interface Watermark {
  image_id: string
  /** Quanto aparece (3 a 60). */
  opacity_pct: number
  /** Da largura útil da página (10 a 100). */
  width_pct: number
}

/** Para que o relatório é feito: a folha A4 (tela e PDF) ou uma planilha do Excel. */
export type Output = 'a4' | 'excel'

/** Tamanho da letra (pt, como no Word): o das tabelas; títulos e textos acompanham. */
export const FONT_SIZE_DEFAULT = 9
export const FONT_SIZES = [7, 8, 9, 10, 11, 12, 14, 16, 18]

export interface Definition {
  schema_version: 1
  page: {
    size: 'A4'
    output?: Output
    orientation: 'portrait' | 'landscape'
    margins_mm: number[]
    font_size?: number
    watermark?: Watermark | null
  }
  data: { datasets: Dataset[]; parameters: Parameter[] }
  layout: { header: Block[]; body: Block[]; footer: Block[] }
}

/** Um passo pelas ligações do catálogo: de `source` (root ou junção) para outra tabela. */
export interface LinkStep {
  via: string[]
  table: TableRef
  /** Nome da ligação ("Departamento", "Gestor imediato"): vira a chave da junção. */
  name: string
}

export interface FieldToAdd {
  path: LinkStep[]
  column: string
  /** Nome que a pessoa vê (para a chave e para desempatar títulos repetidos). */
  label: string
  /** Nome das ligações do caminho, para o título quando o nome se repete. */
  pathLabel: string
}

const clone = <T>(value: T): T => structuredClone(value)

/** "Nome do departamento" → "nome_do_departamento" (chave técnica válida e única). */
export function makeKey(label: string, taken: Iterable<string>): string {
  const used = new Set(taken)
  let base = label
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
  if (!/^[a-z]/.test(base)) base = `c_${base}`.replace(/_+$/, '')
  base = base.slice(0, KEY_MAX)
  if (base === ROOT) base = 'root_1'
  let key = base
  for (let n = 2; used.has(key); n += 1) {
    const suffix = `_${n}`
    key = `${base.slice(0, KEY_MAX - suffix.length)}${suffix}`
  }
  return key
}

export function newDefinition(args: { sourceId: string; root?: TableRef | null; title: string; output?: Output }): Definition {
  const excel = args.output === 'excel'
  return {
    schema_version: 1,
    page: { size: 'A4', ...(excel ? { output: 'excel' as const } : {}), orientation: 'portrait', margins_mm: [20, 15, 20, 15] },
    data: {
      datasets: [{ key: 'dados', source_id: args.sourceId, root: args.root ?? null, joins: [], fields: [] }],
      parameters: [],
    },
    layout: {
      header: [],
      // A planilha é só a tabela (no Excel, a primeira linha já são os títulos das colunas).
      body: excel
        ? [{ type: 'data_table', dataset: 'dados', columns: [] }]
        : [
            { type: 'heading', level: 1, content: [{ type: 'text', text: args.title.slice(0, 5000) }] },
            { type: 'data_table', dataset: 'dados', columns: [] },
          ],
      footer: [],
    },
  }
}

/** O conjunto de dados que o editor monta (o primeiro; os outros passam intactos). */
export function mainDataset(definition: Definition): Dataset {
  const dataset = definition.data.datasets[0]
  if (!dataset) throw new Error('Relatório sem conjunto de dados')
  return dataset
}

/** Posições (em `layout.body`) das tabelas que o editor sabe montar. */
export function editableTables(definition: Definition): number[] {
  const key = mainDataset(definition).key
  return definition.layout.body.flatMap((block, index) =>
    block.type === 'data_table' && block.dataset === key ? [index] : [],
  )
}

function tableAt(definition: Definition, index: number): DataTableBlock {
  const block = definition.layout.body[index]
  if (block?.type !== 'data_table') throw new Error(`Bloco ${index} não é uma tabela`)
  return block
}

const sameTable = (a: TableRef, b: TableRef) => a.schema === b.schema && a.table === b.table
const sameVia = (a: string[], b: string[]) => a.length === b.length && a.every((v, i) => v === b[i])

/** Garante as junções do caminho (reaproveitando as que já existem) e devolve a chave final. */
export function ensureJoins(dataset: Dataset, path: LinkStep[]): string {
  dataset.joins ??= []
  let source = ROOT
  for (const step of path) {
    const existing = dataset.joins.find(
      (j) => j.source === source && sameVia(j.via, step.via) && sameTable(j.table, step.table),
    )
    if (existing) {
      source = existing.key
      continue
    }
    const key = makeKey(step.name, dataset.joins.map((j) => j.key))
    dataset.joins.push({ key, source, via: [...step.via], table: { ...step.table } })
    source = key
  }
  return source
}

/** Referência ao campo (criando as junções do caminho), para filtros. Muta `dataset`. */
export function ensureField(dataset: Dataset, path: LinkStep[], column: string): FieldRef {
  return { table: ensureJoins(dataset, path), column }
}

export function fieldKeys(dataset: Dataset): string[] {
  return [
    ...dataset.fields.map((f) => f.key),
    ...(dataset.calculated ?? []).map((c) => c.key),
    ...(dataset.aggregates ?? []).map((a) => a.key),
  ]
}

/**
 * Inclui um campo como coluna da tabela `tableIndex`, na posição `at` (fim, se omitida). Um campo
 * que já está no conjunto é reaproveitado. `titles` são os títulos que a folha mostra hoje, para
 * desempatar nomes repetidos ("Nome completo (Gestor imediato)").
 */
export function addColumn(
  definition: Definition,
  tableIndex: number,
  field: FieldToAdd,
  titles: string[],
  at?: number,
): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const table = tableAt(next, tableIndex)
  if (table.columns.length >= MAX_COLUMNS) return definition

  const joinKey = ensureJoins(dataset, field.path)
  let existing = dataset.fields.find((f) => f.ref.table === joinKey && f.ref.column === field.column)
  if (!existing) {
    const keyLabel = field.path.length > 0 ? `${field.path.at(-1)?.name} ${field.label}` : field.label
    existing = { key: makeKey(keyLabel, fieldKeys(dataset)), ref: { table: joinKey, column: field.column } }
    dataset.fields.push(existing)
  }
  if (table.columns.some((c) => c.key === existing.key)) return definition // já é coluna
  const column: TableColumn = { key: existing.key }
  if (field.path.length > 0 && titles.includes(field.label)) {
    column.title = `${field.label} (${field.pathLabel})`.slice(0, LABEL_MAX)
  }
  const position = at === undefined ? table.columns.length : Math.max(0, Math.min(at, table.columns.length))
  table.columns.splice(position, 0, column)
  refitWidths(table)
  return next
}

export function moveColumn(definition: Definition, tableIndex: number, from: number, to: number): Definition {
  const columns = tableAt(definition, tableIndex).columns
  if (from === to || to < 0 || to >= columns.length) return definition
  const next = clone(definition)
  const moved = tableAt(next, tableIndex).columns
  const [column] = moved.splice(from, 1)
  if (column) moved.splice(to, 0, column)
  return next
}

export function renameColumn(definition: Definition, tableIndex: number, key: string, title: string): Definition {
  const next = clone(definition)
  const column = tableAt(next, tableIndex).columns.find((c) => c.key === key)
  if (!column) return definition
  const clean = title.replace(/\s+/g, ' ').trimStart().slice(0, LABEL_MAX)
  if (clean.trim()) column.title = clean
  else delete column.title
  return next
}

export function setEmptyMessage(definition: Definition, tableIndex: number, message: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, tableIndex)
  const clean = message.replace(/\s+/g, ' ').trimStart().slice(0, LABEL_MAX)
  if (clean.trim()) table.empty_message = clean
  else delete table.empty_message
  return next
}

// --- Remover sem deixar sobras ------------------------------------------------------------------

/** Tudo em que um objeto com `table` e `column` aparece (referências a campos por junção). */
function collectRefTables(value: unknown, into: Set<string>): void {
  if (Array.isArray(value)) value.forEach((item) => collectRefTables(item, into))
  else if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (typeof record.table === 'string' && typeof record.column === 'string') into.add(record.table)
    Object.values(record).forEach((item) => collectRefTables(item, into))
  }
}

/** Remove junções que nada mais usa (campos, filtros, cálculos ou outras junções). Muta. */
export function pruneJoins(dataset: Dataset): void {
  if (!dataset.joins?.length) return
  const used = new Set<string>()
  collectRefTables({ ...dataset, joins: [] }, used)
  let joins = dataset.joins
  for (;;) {
    const needed = new Set(used)
    joins.forEach((j) => needed.add(j.source))
    const kept = joins.filter((j) => needed.has(j.key))
    if (kept.length === joins.length) break
    joins = kept
  }
  dataset.joins = joins
}

/** O campo ainda é usado fora das colunas da tabela (ordenação, totais, cálculos, textos…)? */
function fieldInUse(definition: Definition, dataset: Dataset, key: string): boolean {
  if (dataset.sort?.some((s) => s.key === key)) return true
  // Cálculo usado num filtro (ex.: só a idade acima de 50, sem a coluna da idade).
  const inFilter = (value: unknown): boolean =>
    Array.isArray(value) ? value.some(inFilter) : Boolean(value && typeof value === 'object' && ((value as { calc?: unknown }).calc === key || Object.values(value).some(inFilter)))
  if (inFilter(dataset.filter)) return true
  if (dataset.group_by?.includes(key)) return true
  if (dataset.aggregates?.some((a) => (a as { of?: string }).of === key)) return true
  const inLayout = (value: unknown): boolean => {
    if (Array.isArray(value)) return value.some(inLayout)
    if (!value || typeof value !== 'object') return false
    const record = value as Record<string, unknown>
    if (record.dataset === dataset.key && record.key === key) return true // campo no texto
    if (record.type === 'data_table' && record.dataset === dataset.key) {
      const table = record as unknown as DataTableBlock
      if (table.columns.some((c) => c.key === key)) return true
    }
    return Object.values(record).some(inLayout)
  }
  return inLayout(definition.layout)
}

export function removeColumn(definition: Definition, tableIndex: number, key: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, tableIndex)
  table.columns = table.columns.filter((c) => c.key !== key)
  refitWidths(table)
  dropIfUnused(next, key)
  return next
}

/** Tira o campo (ou cálculo) do conjunto se nada mais o usa, e as junções que sobrarem. Muta. */
export function dropIfUnused(next: Definition, key: string): void {
  const dataset = mainDataset(next)
  if (fieldInUse(next, dataset, key)) return
  dataset.fields = dataset.fields.filter((f) => f.key !== key)
  if (dataset.calculated) {
    dataset.calculated = dataset.calculated.filter((c) => c.key !== key)
    if (dataset.calculated.length === 0) delete dataset.calculated
  }
  pruneJoins(dataset)
}

/** "a, b e c". */
export function joinWords(words: string[]): string {
  if (words.length <= 1) return words.join('')
  return `${words.slice(0, -1).join(', ')} e ${words.at(-1)}`
}

/** Problemas que impedem salvar ou pré-visualizar (o resto a API confere). */
export function blockingProblem(definition: Definition): string | null {
  if (!mainDataset(definition).root) return 'Escolha a tabela base (em “Relatório”, à direita).'
  const tables = editableTables(definition)
  const dataset = mainDataset(definition)
  const emptyTable = tables.some((index) => {
    const table = tableAt(definition, index)
    return table.columns.length === 0 && !table.summary // a tabela de totais não lista registros
  })
  if (emptyTable || (dataset.fields.length === 0 && !dataset.calculated?.length)) {
    return 'Inclua pelo menos um campo na tabela.'
  }
  return null
}

/** Chave da junção que já faz esse caminho, ou null (sem criar nada). */
export function findJoinKey(dataset: Dataset, path: LinkStep[]): string | null {
  let source = ROOT
  for (const step of path) {
    const join = (dataset.joins ?? []).find(
      (j) => j.source === source && sameVia(j.via, step.via) && sameTable(j.table, step.table),
    )
    if (!join) return null
    source = join.key
  }
  return source
}

/** O campo (caminho + coluna do banco) já é coluna da tabela? */
export function isColumn(definition: Definition, tableIndex: number, path: LinkStep[], column: string): boolean {
  const dataset = mainDataset(definition)
  const joinKey = findJoinKey(dataset, path)
  if (joinKey === null) return false
  const field = dataset.fields.find((f) => f.ref.table === joinKey && f.ref.column === column)
  return Boolean(field && tableAt(definition, tableIndex).columns.some((c) => c.key === field.key))
}

/** Já há algo montado a partir da tabela base (que some ao trocá-la)? */
export function builtOnRoot(definition: Definition): boolean {
  const dataset = mainDataset(definition)
  return (
    dataset.fields.length > 0 ||
    (dataset.calculated ?? []).length > 0 ||
    (dataset.filter?.items.length ?? 0) > 0 ||
    (dataset.sort ?? []).length > 0 ||
    (dataset.group_by ?? []).length > 0 ||
    (dataset.aggregates ?? []).length > 0
  )
}

/**
 * Troca a tabela base. O que dependia da anterior sai: campos, ligações, cálculos, filtros,
 * ordem, agrupamentos e totais, as colunas das tabelas e os valores de campos nos textos.
 * Títulos, textos fixos, perguntas e imagens ficam.
 */
export function changeRoot(definition: Definition, root: TableRef): Definition {
  return resetData(definition, { root })
}

/** Troca o banco de dados: as tabelas são outras, então a tabela base volta a ficar por escolher. */
export function changeSource(definition: Definition, sourceId: string): Definition {
  return resetData(definition, { source_id: sourceId, root: null })
}

function resetData(definition: Definition, patch: Partial<Dataset>): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const { key } = dataset
  Object.assign(dataset, {
    ...patch,
    joins: [],
    fields: [],
    calculated: [],
    filter: null,
    sort: [],
    group_by: [],
    aggregates: [],
  })
  const fromDataset = (inline: Inline) => (inline.type === 'field' || inline.type === 'aggregate') && inline.dataset === key
  const cleanText = (block: TextBlock) => ({ ...block, content: block.content.filter((inline) => !fromDataset(inline)) })
  const cleanBlock = (block: Block): Block => {
    if (block.type === 'heading' || block.type === 'paragraph') return cleanText(block)
    if (block.type === 'data_table' && block.dataset === key) {
      const table: DataTableBlock = { ...block, columns: [] }
      delete table.group_subtotals
      delete table.totals
      return table
    }
    if (block.type === 'record_section' && block.dataset === key) {
      return { ...block, content: block.content.map((child) => (child.type === 'page_break' ? child : cleanText(child))) }
    }
    return block
  }
  next.layout = {
    header: next.layout.header.map(cleanBlock),
    body: next.layout.body.map(cleanBlock),
    footer: next.layout.footer.map(cleanBlock),
  }
  return next
}
