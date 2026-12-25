/**
 * Aparência da tabela: larguras e alinhamento das colunas e o estilo (linhas, zebrado, compacta).
 * Cada função devolve um documento novo.
 */

import type { TableStyle } from '@/features/reports/table-style'

import type { Align, DataTableBlock, Definition } from './definition'

const clone = <T>(value: T): T => structuredClone(value)

function tableAt(definition: Definition, block: number): DataTableBlock {
  const table = definition.layout.body[block]
  if (table?.type !== 'data_table') throw new Error(`Bloco ${block} não é uma tabela`)
  return table
}

// --- Larguras ------------------------------------------------------------------------------------

/** Menor largura de uma coluna (em % da tabela), para ela nunca sumir. */
export const minWidth = (columns: number) => Math.max(1, Math.min(5, Math.floor(100 / columns)))

/** Larguras definidas em todas as colunas (senão, a tabela ainda está no automático). */
export function explicitWidths(table: DataTableBlock): number[] | null {
  const widths = table.columns.map((c) => c.width_pct ?? null)
  return widths.every((w): w is number => w !== null) ? widths : null
}

/**
 * Larguras de agora: as definidas ou, ainda no automático, as medidas na folha de desenho (a linha
 * de cabeçalho marcada com `data-table-head`). Sem folha na tela, colunas iguais.
 */
export function currentWidths(table: DataTableBlock, block: number): number[] {
  const explicit = explicitWidths(table)
  if (explicit) return explicit
  const row = document.querySelector(`[data-table-head="${block}"]`)
  const measured = row ? [...row.children].map((cell) => cell.getBoundingClientRect().width) : []
  return measured.length === table.columns.length ? measured : table.columns.map(() => 1)
}

/** Proporções quaisquer (ex.: as medidas na tela) → inteiros que somam 100, nenhum abaixo do mínimo. */
export function fitWidths(raw: number[]): number[] {
  const min = minWidth(raw.length)
  const total = raw.reduce((sum, value) => sum + Math.max(0, value), 0) || raw.length
  const widths = raw.map((value) => Math.max(min, Math.round((Math.max(0, value) / total) * 100)))
  // O arredondamento sobra ou falta um pouco: acerta nas colunas mais largas (ou nas mais estreitas).
  let diff = 100 - widths.reduce((sum, value) => sum + value, 0)
  while (diff !== 0) {
    const step = diff > 0 ? 1 : -1
    const candidates = widths.map((w, i) => [w, i] as const).filter(([w]) => step > 0 || w > min)
    if (candidates.length === 0) break
    const [, index] = candidates.reduce((best, item) => (step > 0 ? (item[0] < best[0] ? item : best) : item[0] > best[0] ? item : best))
    widths[index] = (widths[index] ?? 0) + step
    diff -= step
  }
  return widths
}

/**
 * Arrasta a borda entre a coluna `index` e a seguinte: uma ganha o que a outra perde (a tabela
 * ocupa sempre a largura da página). `current` são as larguras de agora — as definidas ou, se
 * ainda automáticas, as medidas na tela. A partir daí todas as colunas passam a ter largura.
 */
export function resizeColumn(definition: Definition, block: number, index: number, delta: number, current: number[]): Definition {
  const table = tableAt(definition, block)
  if (index < 0 || index + 1 >= table.columns.length || current.length !== table.columns.length) return definition
  const widths = fitWidths(current)
  const min = minWidth(widths.length)
  const left = widths[index] ?? min
  const right = widths[index + 1] ?? min
  const moved = Math.max(-(left - min), Math.min(right - min, Math.round(delta)))
  widths[index] = left + moved
  widths[index + 1] = right - moved
  const next = clone(definition)
  tableAt(next, block).columns.forEach((column, position) => {
    column.width_pct = widths[position]
  })
  return next
}

/** Mais larga/mais estreita pelo painel: troca com a vizinha da direita (a última, com a da esquerda). */
export function changeWidth(definition: Definition, block: number, index: number, delta: number, current: number[]): Definition {
  const last = tableAt(definition, block).columns.length - 1
  return index < last
    ? resizeColumn(definition, block, index, delta, current)
    : resizeColumn(definition, block, index - 1, -delta, current)
}

/**
 * Depois de incluir ou retirar colunas numa tabela com larguras: a coluna nova ganha a largura
 * média e todas se ajustam para somar 100% de novo. Sem larguras, nada muda. Muta.
 */
export function refitWidths(table: DataTableBlock): void {
  const explicit = table.columns.flatMap((c) => (c.width_pct == null ? [] : [c.width_pct]))
  if (explicit.length === 0) return
  const average = explicit.reduce((sum, value) => sum + value, 0) / explicit.length
  const widths = fitWidths(table.columns.map((c) => c.width_pct ?? average))
  table.columns.forEach((column, position) => {
    column.width_pct = widths[position]
  })
}

/** Volta todas as colunas para a largura automática (pelo conteúdo). */
export function resetWidths(definition: Definition, block: number): Definition {
  const next = clone(definition)
  for (const column of tableAt(next, block).columns) delete column.width_pct
  return next
}

// --- Alinhamento e estilo ------------------------------------------------------------------------

export type ColumnAlign = Exclude<Align, 'justify'>

export function setColumnAlign(definition: Definition, block: number, key: string, align: ColumnAlign | null): Definition {
  const next = clone(definition)
  const column = tableAt(next, block).columns.find((c) => c.key === key)
  if (!column) return definition
  if (align) column.align = align
  else delete column.align
  return next
}

export function setTableStyle(definition: Definition, block: number, patch: TableStyle): Definition {
  const next = clone(definition)
  const table = tableAt(next, block)
  const style = { ...table.style, ...patch }
  // Só guarda o que difere do padrão (documentos antigos continuam iguais).
  if (style.lines === 'rows') delete style.lines
  if (!style.striped) delete style.striped
  if (!style.compact) delete style.compact
  if (Object.keys(style).length > 0) table.style = style
  else delete table.style
  return next
}
