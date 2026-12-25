/**
 * Gráficos da folha: um ponto por grupo do primeiro nível, com um total por grupo (as mesmas
 * regras da API). Cada função devolve um documento novo.
 */

import { type ChartBlock, type ChartKind, type ChartOrder, type Definition, editableTables, mainDataset } from './definition'
import { addTotal } from './table'

export { dropCharts } from './table'

export const CHART_KINDS: { kind: ChartKind; label: string }[] = [
  { kind: 'column', label: 'Colunas' },
  { kind: 'bar', label: 'Barras deitadas' },
  { kind: 'pie', label: 'Pizza' },
  { kind: 'line', label: 'Linha' },
]

export const CHART_ORDERS: { order: ChartOrder; label: string }[] = [
  { order: 'group', label: 'A dos grupos' },
  { order: 'value_desc', label: 'Do maior para o menor' },
  { order: 'value_asc', label: 'Do menor para o maior' },
]

export const MAX_CHART_ITEMS = 50

/** Dá para fazer gráfico: o relatório está agrupado. */
export const canChart = (definition: Definition): boolean => Boolean(mainDataset(definition).group_by?.length)

/** Os totais por grupo do conjunto principal (o que o gráfico pode mostrar). */
export function chartValues(definition: Definition): { key: string; label: string }[] {
  const dataset = mainDataset(definition)
  const shown = new Set(
    definition.layout.body.flatMap((b) => (b.type === 'data_table' && b.dataset === dataset.key ? (b.group_subtotals ?? []) : [])),
  )
  return (dataset.aggregates ?? []).filter((a) => shown.has(a.key)).map((a) => ({ key: a.key, label: a.label ?? a.key }))
}

/** O gráfico novo (colunas com o primeiro total por grupo; sem nenhum, entra a quantidade). */
export function prepareChart(definition: Definition): { definition: Definition; block: ChartBlock } | null {
  if (!canChart(definition)) return null
  let next = definition
  if (chartValues(next).length === 0) {
    const table = editableTables(next)[0]
    if (table === undefined) return null
    next = addTotal(next, table, { fn: 'count', of: null, label: 'Quantidade', place: 'group' })
  }
  const value = chartValues(next)[0]
  if (!value) return null
  return { definition: next, block: { type: 'chart', dataset: mainDataset(next).key, kind: 'column', value: value.key, show_values: true } }
}
