/**
 * Pendências da conferência (`/reports/validate`) → o ponto do editor onde se corrige: a coluna,
 * o bloco, a tabela, o painel de filtros e perguntas ou o cálculo.
 */

import type { Issue } from '@/features/reports/types'

import { type Definition, editableTables, mainDataset } from './definition'
import type { Area, BlockRef } from './layout'
import type { Selection } from './selection'

export type IssueTarget = { kind: 'select'; selection: Selection } | { kind: 'filters' } | { kind: 'calc'; key: string }

const AREAS: Area[] = ['header', 'body', 'footer']

/** "data.datasets[0].fields[3].ref" → ['data', 'datasets', 0, 'fields', 3, 'ref'] */
export function pathParts(path: string): (string | number)[] {
  return [...path.matchAll(/([A-Za-z_]+)|\[(\d+)\]/g)].map((match) => (match[2] !== undefined ? Number(match[2]) : (match[1] ?? '')))
}

/** Onde aparece um campo ou cálculo: na coluna de uma tabela, senão nas opções da tabela. */
function keyTarget(definition: Definition, key: string): IssueTarget | null {
  const tables = editableTables(definition)
  for (const block of tables) {
    const table = definition.layout.body[block]
    if (table?.type === 'data_table' && table.columns.some((c) => c.key === key)) {
      return { kind: 'select', selection: { kind: 'column', block, key } }
    }
  }
  return tables[0] === undefined ? null : { kind: 'select', selection: { kind: 'table', block: tables[0] } }
}

function layoutTarget(definition: Definition, parts: (string | number)[]): IssueTarget | null {
  const [, area, index, part, position] = parts
  if (!AREAS.includes(area as Area) || typeof index !== 'number') return null
  const block = definition.layout[area as Area][index]
  if (!block) return null
  if (block.type === 'data_table') {
    if (area !== 'body' || !editableTables(definition).includes(index)) return null
    const column = part === 'columns' && typeof position === 'number' ? block.columns[position] : undefined
    return {
      kind: 'select',
      selection: column ? { kind: 'column', block: index, key: column.key } : { kind: 'table', block: index },
    }
  }
  const ref: BlockRef =
    block.type === 'record_section' && part === 'content' && typeof position === 'number' && block.content[position]
      ? { area: area as Area, index, child: position }
      : { area: area as Area, index }
  return { kind: 'select', selection: { kind: 'block', ref } }
}

function dataTarget(definition: Definition, parts: (string | number)[]): IssueTarget | null {
  const [, group, dataset, part, position] = parts
  if (group === 'parameters') return { kind: 'filters' }
  if (group !== 'datasets' || dataset !== 0) return null // outros conjuntos não aparecem no editor
  const main = mainDataset(definition)
  if (part === 'filter') return { kind: 'filters' }
  if (part === 'fields' && typeof position === 'number') {
    const field = main.fields[position]
    return field ? keyTarget(definition, field.key) : null
  }
  if (part === 'calculated' && typeof position === 'number') {
    const calculated = main.calculated?.[position]
    if (!calculated) return null
    const target = keyTarget(definition, calculated.key)
    return target?.kind === 'select' && target.selection.kind === 'column' ? target : { kind: 'calc', key: calculated.key }
  }
  // Junções, agrupamento, ordem, totais, limite: tudo nas opções da tabela.
  const table = editableTables(definition)[0]
  return table === undefined ? null : { kind: 'select', selection: { kind: 'table', block: table } }
}

export function locateIssue(definition: Definition, path: string): IssueTarget | null {
  const parts = pathParts(path)
  if (parts[0] === 'layout') return layoutTarget(definition, parts)
  if (parts[0] === 'data') return dataTarget(definition, parts)
  if (parts[0] === 'page') return { kind: 'select', selection: { kind: 'report' } }
  return null
}

/** Chave de um bloco da folha (a mesma usada nas marcas). */
export const blockKey = (ref: BlockRef) => `${ref.area}:${ref.index}:${ref.child ?? ''}`

export interface IssueMarks {
  /** `${tabela}:${chave}` */
  columns: Set<string>
  tables: Set<number>
  blocks: Set<string>
}

/** O que marcar na folha: as colunas, tabelas e blocos com pendência. */
export function issueMarks(definition: Definition, issues: Issue[]): IssueMarks {
  const marks: IssueMarks = { columns: new Set(), tables: new Set(), blocks: new Set() }
  for (const issue of issues) {
    const target = locateIssue(definition, issue.path)
    if (target?.kind !== 'select') continue
    const selection = target.selection
    if (selection.kind === 'column') marks.columns.add(`${selection.block}:${selection.key}`)
    else if (selection.kind === 'table') marks.tables.add(selection.block)
    else if (selection.kind === 'block') marks.blocks.add(blockKey(selection.ref))
  }
  return marks
}
