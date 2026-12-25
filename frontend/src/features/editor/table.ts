/**
 * Agrupar, ordenar, totais, formato das colunas e cálculos — sobre o documento do relatório,
 * com as mesmas regras da API (validation.py). Cada função devolve um documento novo.
 */

import { refitWidths } from './appearance'
import { type CalcSpec, buildExpr } from './calculations'
import {
  type AggregateFn,
  type ChartBlock,
  type DataTableBlock,
  type Dataset,
  type Definition,
  type Format,
  type GroupCondition,
  type Highlight,
  type LinkStep,
  MAX_COLUMNS,
  dropIfUnused,
  ensureField,
  fieldKeys,
  mainDataset,
  makeKey,
  pruneJoins,
} from './definition'
import type { FieldType } from './filters'

export const MAX_GROUP_LEVELS = 5
export const MAX_SORT = 10
export const MAX_TOTALS = 10

export type TotalPlace = 'report' | 'group' | 'both'

const clone = <T>(value: T): T => structuredClone(value)

function tableAt(definition: Definition, block: number): DataTableBlock {
  const table = definition.layout.body[block]
  if (table?.type !== 'data_table') throw new Error(`Bloco ${block} não é uma tabela`)
  return table
}

/** Tira (de `next`, mutável) os gráficos do conjunto principal que `which` aponta. */
export function dropCharts(next: Definition, which: (chart: ChartBlock) => boolean): void {
  const key = mainDataset(next).key
  next.layout.body = next.layout.body.filter((b) => !(b.type === 'chart' && b.dataset === key && which(b)))
}

function mainTables(definition: Definition): DataTableBlock[] {
  const key = mainDataset(definition).key
  return definition.layout.body.filter((b): b is DataTableBlock => b.type === 'data_table' && b.dataset === key)
}

// --- Formatos (os mesmos da API) ----------------------------------------------------------------

export const FORMATS_BY_TYPE: Record<FieldType, Format[]> = {
  text: ['text', 'cpf', 'cnpj'],
  integer: ['integer', 'decimal', 'currency_brl', 'percent', 'text', 'cpf', 'cnpj'],
  decimal: ['decimal', 'integer', 'currency_brl', 'percent', 'text'],
  date: ['date', 'text'],
  datetime: ['datetime', 'date', 'time', 'text'],
  time: ['time', 'text'],
  boolean: ['yes_no', 'text'],
}

export const FORMAT_LABELS: Record<Format, string> = {
  text: 'Texto, como está no banco',
  integer: 'Número inteiro (1.234)',
  decimal: 'Número com 2 casas (1.234,56)',
  currency_brl: 'Moeda (R$ 1.234,56)',
  percent: 'Percentual (15,3%)',
  date: 'Data (31/12/2025)',
  datetime: 'Data e hora (31/12/2025 08:30)',
  time: 'Hora (08:30)',
  cpf: 'CPF (000.000.000-00)',
  cnpj: 'CNPJ (00.000.000/0000-00)',
  yes_no: 'Sim/Não',
}

export function setColumnFormat(definition: Definition, block: number, key: string, format: Format | null): Definition {
  const next = clone(definition)
  const column = tableAt(next, block).columns.find((c) => c.key === key)
  if (!column) return definition
  if (format) column.format = format
  else delete column.format
  return next
}

/** As regras de cor da coluna (vazio = sem destaque). */
export function setHighlights(definition: Definition, block: number, key: string, highlights: Highlight[]): Definition {
  const next = clone(definition)
  const column = tableAt(next, block).columns.find((c) => c.key === key)
  if (!column) return definition
  if (highlights.length > 0) column.highlights = highlights
  else delete column.highlights
  return next
}

/** “Uma página para cada grupo” (precisa de agrupamento e da lista de registros). */
export function setPagePerGroup(definition: Definition, block: number, on: boolean): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  if (on && mainDataset(next).group_by?.length && !table.summary) table.page_per_group = true
  else delete table.page_per_group
  return next
}

// --- Campos que não são colunas (para agrupar e ordenar) -------------------------------------------

/** Chave do campo no conjunto (criando-o, com as junções, se ainda não existe). Muta. */
function fieldKey(next: Definition, path: LinkStep[], column: string, label: string): string {
  const dataset = mainDataset(next)
  const ref = ensureField(dataset, path, column)
  const existing = dataset.fields.find((f) => f.ref.table === ref.table && f.ref.column === ref.column)
  if (existing) return existing.key
  const keyLabel = path.length > 0 ? `${path.at(-1)?.name} ${label}` : label
  const key = makeKey(keyLabel, fieldKeys(dataset))
  dataset.fields.push({ key, ref })
  return key
}

export type NewKey = { key: string } | { path: LinkStep[]; column: string; label: string }

function resolveKey(next: Definition, target: NewKey): string {
  return 'key' in target ? target.key : fieldKey(next, target.path, target.column, target.label)
}

// --- Agrupar ------------------------------------------------------------------------------------

export function addGroupLevel(definition: Definition, target: NewKey): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const key = resolveKey(next, target)
  dataset.group_by ??= []
  if (dataset.group_by.includes(key) || dataset.group_by.length >= MAX_GROUP_LEVELS) return definition
  dataset.group_by.push(key)
  return next
}

/** Sem agrupamento, totais por grupo passam a ser do relatório (a API recusa o contrário). */
function ungroupTotals(next: Definition): void {
  const dataset = mainDataset(next)
  if (dataset.group_by?.length) return
  delete dataset.group_by
  for (const aggregate of dataset.aggregates ?? []) {
    if (aggregate.scope === 'group' || aggregate.scope === 'both' || aggregate.scope === undefined) aggregate.scope = 'report'
  }
  dropCharts(next, () => true) // o gráfico mostra os grupos
  for (const table of mainTables(next)) {
    for (const key of table.group_subtotals ?? []) {
      table.totals ??= []
      if (!table.totals.includes(key)) table.totals.push(key)
    }
    delete table.group_subtotals
    delete table.summary
    delete table.group_filter
    delete table.group_order
    delete table.page_per_group
  }
}

/** “Só os totais de cada grupo”: precisa de agrupamento e de um total por grupo. */
export function canSummarize(definition: Definition, table: DataTableBlock): boolean {
  return Boolean(mainDataset(definition).group_by?.length) && Boolean(table.group_subtotals?.length)
}

export function setSummary(definition: Definition, block: number, on: boolean): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  if (on && canSummarize(next, table)) {
    table.summary = true
    delete table.page_per_group
    table.shares = (table.shares ?? []).filter((s) => s.within !== 'group')
    if (table.shares.length === 0) delete table.shares
  } else {
    delete table.summary
    delete table.group_filter
    delete table.group_order
    delete table.pivot
    delete table.pivot_value
    delete table.pivot_change
  }
  return next
}

/** A matriz cabe: tabela de totais com dois agrupamentos ou mais (o último vira as colunas). */
export function canPivot(definition: Definition, table: DataTableBlock): boolean {
  return Boolean(table.summary) && (mainDataset(definition).group_by?.length ?? 0) >= 2
}

/** Liga ou desliga a matriz, escolhe o total de cada cruzamento e a comparação das colunas. */
export function setPivot(
  definition: Definition,
  block: number,
  patch: { on?: boolean; value?: string; change?: boolean },
): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  if (patch.on === false || !canPivot(next, table)) {
    delete table.pivot
    delete table.pivot_value
    delete table.pivot_change
    return next
  }
  table.pivot = true
  delete table.shares
  delete table.page_per_group
  if (patch.value !== undefined) table.pivot_value = patch.value
  if (!table.pivot_value || !table.group_subtotals?.includes(table.pivot_value)) table.pivot_value = table.group_subtotals?.[0] ?? null
  if (patch.change !== undefined) {
    if (patch.change) table.pivot_change = true
    else delete table.pivot_change
  }
  return next
}

/** Liga ou desliga a barra de dados numa coluna. */
export function setBar(definition: Definition, block: number, key: string, on: boolean): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  const bars = (table.bars ?? []).filter((k) => k !== key)
  if (on) bars.push(key)
  if (bars.length > 0) table.bars = bars
  else delete table.bars
  return next
}

/** O relatório já tem uma segunda tabela só com os totais de cada grupo (aba de resumo)? */
export function hasSummaryTable(definition: Definition): boolean {
  const key = mainDataset(definition).key
  return definition.layout.body.some((b) => b.type === 'data_table' && b.dataset === key && b.summary)
}

/** Uma segunda tabela, só com os totais de cada grupo, depois da lista (no Excel, a aba
 *  “Resumo”), com o título acima. */
export function addSummaryTable(definition: Definition, block: number, title = 'Resumo'): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  const summary: DataTableBlock = {
    type: 'data_table',
    dataset: table.dataset,
    columns: [],
    summary: true,
    group_subtotals: [...(table.group_subtotals ?? [])],
    ...(table.totals?.length ? { totals: [...table.totals] } : {}),
  }
  next.layout.body.splice(block + 1, 0, { type: 'heading', level: 2, content: [{ type: 'text', text: title }] }, summary)
  return next
}

export const MAX_TOP = 1000

/** “Só os N primeiros” (null = todos). */
export function setTop(definition: Definition, block: number, top: number | null): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  if (top && top >= 1) table.top = Math.min(Math.floor(top), MAX_TOP)
  else delete table.top
  return next
}

/** Ordem dos grupos pelo valor de um total (null = pelo próprio grupo). */
export function setGroupOrder(definition: Definition, block: number, order: { key: string; dir: 'asc' | 'desc' } | null): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  if (order) table.group_order = order
  else delete table.group_order
  return next
}

export function addGroupCondition(definition: Definition, block: number, key: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  table.group_filter = [...(table.group_filter ?? []), { key, operator: 'greater_than', value: 0 }]
  return next
}

export function updateGroupCondition(definition: Definition, block: number, index: number, patch: Partial<GroupCondition>): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  const current = table.group_filter?.[index]
  if (!current) return definition
  const merged = { ...current, ...patch }
  if (patch.operator && (patch.operator === 'between') !== (current.operator === 'between')) {
    const first = (Array.isArray(current.value) ? current.value[0] : current.value) ?? 0
    merged.value = patch.operator === 'between' ? ([first, first] as number[]) : first
  }
  table.group_filter![index] = merged as GroupCondition
  return next
}

export function removeGroupCondition(definition: Definition, block: number, index: number): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  table.group_filter = (table.group_filter ?? []).filter((_, i) => i !== index)
  if (table.group_filter.length === 0) delete table.group_filter
  return next
}

/** Totais que servem de base a um percentual: somas (e quantidades, na tabela de totais). */
export function shareTotals(definition: Definition, table: DataTableBlock, within: 'group' | 'report'): string[] {
  const aggregates = mainDataset(definition).aggregates ?? []
  return aggregates
    .filter((a) => a.fn === 'sum' || (table.summary && a.fn === 'count'))
    .filter((a) => {
      const scope = a.scope ?? 'both'
      return within === 'group' ? scope !== 'report' : scope !== 'group' || Boolean(table.summary)
    })
    .filter((a) => !table.summary || (table.group_subtotals ?? []).includes(a.key))
    .map((a) => a.key)
}

export function addShare(definition: Definition, block: number, total: string, within: 'group' | 'report', label: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  const taken = [...fieldKeys(mainDataset(next)), ...(table.shares ?? []).map((s) => s.key)]
  // Na tabela de totais, o todo é o total geral: o total passa a valer também no relatório.
  const aggregate = mainDataset(next).aggregates?.find((a) => a.key === total)
  if (table.summary && aggregate?.scope === 'group') aggregate.scope = 'both'
  table.shares = [...(table.shares ?? []), { key: makeKey(label, taken), label, total, within }]
  return next
}

export function removeShare(definition: Definition, block: number, key: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  table.shares = (table.shares ?? []).filter((s) => s.key !== key)
  if (table.shares.length === 0) delete table.shares
  return next
}

/** Tira das condições e da ordem dos grupos um total que deixou de ser por grupo. */
function forgetGroupTotal(table: DataTableBlock, key: string): void {
  table.group_filter = (table.group_filter ?? []).filter((c) => c.key !== key)
  if (table.group_filter.length === 0) delete table.group_filter
  if (table.group_order?.key === key) delete table.group_order
}

export function removeGroupLevel(definition: Definition, index: number): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const [key] = dataset.group_by?.splice(index, 1) ?? []
  ungroupTotals(next)
  if (key) dropIfUnused(next, key)
  return next
}

function move<T>(list: T[] | undefined, index: number, delta: -1 | 1): boolean {
  if (!list) return false
  const target = index + delta
  if (target < 0 || target >= list.length) return false
  const [item] = list.splice(index, 1)
  if (item === undefined) return false
  list.splice(target, 0, item)
  return true
}

export function moveGroupLevel(definition: Definition, index: number, delta: -1 | 1): Definition {
  const next = clone(definition)
  return move(mainDataset(next).group_by, index, delta) ? next : definition
}

// --- Ordenar ------------------------------------------------------------------------------------

/** Como cada tipo lê a ordem crescente e a decrescente. */
export const DIRECTIONS: Record<FieldType | 'other', [string, string]> = {
  text: ['A → Z', 'Z → A'],
  integer: ['Menor → maior', 'Maior → menor'],
  decimal: ['Menor → maior', 'Maior → menor'],
  date: ['Mais antiga → mais recente', 'Mais recente → mais antiga'],
  datetime: ['Mais antiga → mais recente', 'Mais recente → mais antiga'],
  time: ['Mais cedo → mais tarde', 'Mais tarde → mais cedo'],
  boolean: ['Não → Sim', 'Sim → Não'],
  other: ['Crescente', 'Decrescente'],
}

export function addSort(definition: Definition, target: NewKey): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const key = resolveKey(next, target)
  dataset.sort ??= []
  if (dataset.sort.some((s) => s.key === key) || dataset.sort.length >= MAX_SORT) return definition
  dataset.sort.push({ key, dir: 'asc' })
  return next
}

export function setSortDir(definition: Definition, index: number, dir: 'asc' | 'desc'): Definition {
  const next = clone(definition)
  const item = mainDataset(next).sort?.[index]
  if (!item) return definition
  item.dir = dir
  return next
}

export function removeSort(definition: Definition, index: number): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const [item] = dataset.sort?.splice(index, 1) ?? []
  if (dataset.sort?.length === 0) delete dataset.sort
  if (item) dropIfUnused(next, item.key)
  return next
}

export function moveSort(definition: Definition, index: number, delta: -1 | 1): Definition {
  const next = clone(definition)
  return move(mainDataset(next).sort, index, delta) ? next : definition
}

/** Arrastar na lista: o critério da posição `from` vai para `to` (a hierarquia da ordem). */
export function reorderSort(definition: Definition, from: number, to: number): Definition {
  const next = clone(definition)
  const list = mainDataset(next).sort
  if (!list || from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return definition
  const [item] = list.splice(from, 1)
  if (item === undefined) return definition
  list.splice(to, 0, item)
  return next
}

// --- Totais -------------------------------------------------------------------------------------

export const FN_LABELS: Record<AggregateFn, string> = {
  count: 'Quantidade de registros',
  count_distinct: 'Quantidade sem repetir',
  sum: 'Soma',
  avg: 'Média',
  min: 'Menor valor',
  max: 'Maior valor',
}

/** Onde um total da tabela aparece, pelas listas da tabela. */
export function totalPlace(table: DataTableBlock, key: string): TotalPlace | null {
  const inReport = table.totals?.includes(key) ?? false
  const inGroups = table.group_subtotals?.includes(key) ?? false
  return inReport && inGroups ? 'both' : inGroups ? 'group' : inReport ? 'report' : null
}

/** Totais que a tabela mostra (no fim, em cada grupo ou nos dois), sem repetir. */
export function tableTotals(table: DataTableBlock): string[] {
  return [...new Set([...(table.totals ?? []), ...(table.group_subtotals ?? [])])]
}

function placeTotal(next: Definition, block: number, key: string, place: TotalPlace): void {
  const table = tableAt(next, block)
  const aggregate = mainDataset(next).aggregates?.find((a) => a.key === key)
  if (!aggregate) return
  const grouped = Boolean(mainDataset(next).group_by?.length)
  const where: TotalPlace = grouped ? place : 'report'
  const inReport = where !== 'group'
  const inGroups = where !== 'report'
  table.totals = (table.totals ?? []).filter((k) => k !== key)
  table.group_subtotals = (table.group_subtotals ?? []).filter((k) => k !== key)
  if (inReport) table.totals.push(key)
  if (inGroups) table.group_subtotals.push(key)
  if (table.totals.length === 0) delete table.totals
  if (!table.group_subtotals.includes(key)) {
    forgetGroupTotal(table, key)
    dropCharts(next, (chart) => chart.value === key)
  }
  if (table.group_subtotals.length === 0) {
    delete table.group_subtotals
    delete table.summary // sem total por grupo, volta a listar
  }
  // Usado também num texto do relatório: precisa continuar valendo para o relatório inteiro.
  aggregate.scope = where === 'group' && usedInTexts(next, key) ? 'both' : where
}

function usedInTexts(definition: Definition, key: string): boolean {
  const dataset = mainDataset(definition).key
  const walk = (value: unknown): boolean => {
    if (Array.isArray(value)) return value.some(walk)
    if (!value || typeof value !== 'object') return false
    const record = value as Record<string, unknown>
    return (record.type === 'aggregate' && record.dataset === dataset && record.key === key) || Object.values(record).some(walk)
  }
  return walk(definition.layout)
}

export function defaultTotalLabel(fn: AggregateFn, ofLabel: string | null): string {
  if (fn === 'count') return 'Quantidade'
  const names: Record<AggregateFn, string> = {
    count: 'Quantidade',
    count_distinct: 'Quantidade de',
    sum: 'Total de',
    avg: 'Média de',
    min: 'Menor',
    max: 'Maior',
  }
  return `${names[fn]} ${ofLabel ?? ''}`.trim().slice(0, 120)
}

export function addTotal(
  definition: Definition,
  block: number,
  total: { fn: AggregateFn; of: string | null; label: string; place: TotalPlace; format?: Format | null },
): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  if (tableTotals(tableAt(next, block)).length >= MAX_TOTALS) return definition
  const key = makeKey(total.label || 'total', fieldKeys(dataset))
  dataset.aggregates ??= []
  dataset.aggregates.push({
    key,
    fn: total.fn,
    ...(total.fn === 'count' || !total.of ? {} : { of: total.of }),
    scope: 'report',
    label: total.label.slice(0, 120) || null,
    ...(total.format ? { format: total.format } : {}),
  })
  placeTotal(next, block, key, total.place)
  return next
}

export function updateTotal(
  definition: Definition,
  key: string,
  patch: { fn?: AggregateFn; of?: string | null; label?: string; format?: Format | null },
): Definition {
  const next = clone(definition)
  const aggregate = mainDataset(next).aggregates?.find((a) => a.key === key)
  if (!aggregate) return definition
  if (patch.fn !== undefined) aggregate.fn = patch.fn
  if (patch.of !== undefined) aggregate.of = patch.of
  if (aggregate.fn === 'count') delete aggregate.of
  if (patch.label !== undefined) aggregate.label = patch.label.replace(/\s+/g, ' ').trimStart().slice(0, 120) || null
  if (patch.format !== undefined) {
    if (patch.format) aggregate.format = patch.format
    else delete aggregate.format
  }
  return next
}

export function setTotalPlace(definition: Definition, block: number, key: string, place: TotalPlace): Definition {
  const next = clone(definition)
  placeTotal(next, block, key, place)
  return next
}

/** Tira o total da tabela; o total some do relatório se nada mais o usa (ex.: um texto). */
export function removeTotal(definition: Definition, block: number, key: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  table.totals = (table.totals ?? []).filter((k) => k !== key)
  table.group_subtotals = (table.group_subtotals ?? []).filter((k) => k !== key)
  if (table.totals.length === 0) delete table.totals
  forgetGroupTotal(table, key)
  dropCharts(next, (chart) => chart.value === key)
  table.shares = (table.shares ?? []).filter((s) => s.total !== key)
  if (table.shares.length === 0) delete table.shares
  if (table.group_subtotals.length === 0) {
    delete table.group_subtotals
    delete table.summary
  }
  const dataset = mainDataset(next)
  const inOtherTables = mainTables(next).some((t) => tableTotals(t).includes(key))
  if (!inOtherTables && !usedInTexts(next, key)) {
    const removed = dataset.aggregates?.find((a) => a.key === key)
    dataset.aggregates = (dataset.aggregates ?? []).filter((a) => a.key !== key)
    if (dataset.aggregates.length === 0) delete dataset.aggregates
    if (removed?.of) dropIfUnused(next, removed.of)
  }
  return next
}

// --- Cálculos -----------------------------------------------------------------------------------

/**
 * Monta o modelo do cálculo sobre o conjunto que vai ser gravado: campos escolhidos pelas ligações
 * ganham as junções ali (`ensureField`).
 */
export type SpecBuilder = (dataset: Dataset) => CalcSpec

/** Novo cálculo, já como coluna da tabela `block`. */
export function addCalculated(definition: Definition, block: number, label: string, build: SpecBuilder): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const table = tableAt(next, block)
  if (table.columns.length >= MAX_COLUMNS) return definition
  const key = makeKey(label || 'calculo', fieldKeys(dataset))
  dataset.calculated ??= []
  dataset.calculated.push({ key, label: label.slice(0, 120), expr: buildExpr(build(dataset)) })
  table.columns.push({ key })
  refitWidths(table)
  return next
}

export function updateCalculated(definition: Definition, key: string, label: string, build: SpecBuilder): Definition {
  const next = clone(definition)
  const dataset = mainDataset(next)
  const calculated = dataset.calculated?.find((c) => c.key === key)
  if (!calculated) return definition
  calculated.label = label.slice(0, 120)
  calculated.expr = buildExpr(build(dataset))
  pruneJoins(dataset)
  return next
}

/** Um cálculo que já existe vira coluna da tabela. */
export function addCalculatedColumn(definition: Definition, block: number, key: string): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  if (table.columns.some((c) => c.key === key) || table.columns.length >= MAX_COLUMNS) return definition
  table.columns.push({ key })
  refitWidths(table)
  return next
}
