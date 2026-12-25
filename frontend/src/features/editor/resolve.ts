import type { LogicalType, TableDetail } from '@/features/catalog/types'
import { shownName } from '@/features/catalog/labels'

import { ROOT, type Dataset, type Definition, type Join, type TableRef, mainDataset } from './definition'

/** Detalhe do catálogo de uma tabela do banco (carregado sob demanda). */
export type TableLookup = (ref: TableRef) => TableDetail | undefined

export const refId = (ref: TableRef) => `${ref.schema}.${ref.table}`

export function tableOf(dataset: Dataset, key: string): TableRef | undefined {
  if (key === ROOT) return dataset.root ?? undefined
  return dataset.joins?.find((j) => j.key === key)?.table
}

/** Tabelas do banco que o conjunto usa (a principal e as das junções). */
export function tablesInUse(dataset: Dataset): TableRef[] {
  return [...(dataset.root ? [dataset.root] : []), ...(dataset.joins ?? []).map((j) => j.table)]
}

/** Nome da ligação que a junção segue ("Departamento"), pelo catálogo da tabela de origem. */
function joinName(dataset: Dataset, join: Join, lookup: TableLookup): string {
  const source = tableOf(dataset, join.source)
  const detail = source ? lookup(source) : undefined
  const target = lookup(join.table)
  const link = detail?.references.find(
    (r) =>
      r.pairs.length === join.via.length &&
      r.pairs.every((p, i) => p.from_column.name === join.via[i]) &&
      (target ? r.to_table_id === target.id : r.to_table_name === join.table.table),
  )
  if (link) return link.name
  return target ? shownName(target) : join.table.table
}

/** Caminho pelas ligações até a junção: ["Colaboradores", "Departamento"]. */
function pathTo(dataset: Dataset, key: string, lookup: TableLookup): string[] {
  const names: string[] = []
  let current = key
  for (let guard = 0; current !== ROOT && guard < 25; guard += 1) {
    const join = dataset.joins?.find((j) => j.key === current)
    if (!join) break
    names.unshift(joinName(dataset, join, lookup))
    current = join.source
  }
  const root = dataset.root ? lookup(dataset.root) : undefined
  return [root ? shownName(root) : (dataset.root?.table ?? ''), ...names]
}

export interface ColumnInfo {
  key: string
  /** O que a folha mostra: o título da coluna ou o nome padrão. */
  title: string
  /** Nome padrão (sem o título próprio da coluna). */
  defaultTitle: string
  type: LogicalType | null
  /** De onde vem: ["Colaboradores", "Departamento", "Nome do departamento"]. */
  origin: string[]
  calculated: boolean
}

/** Como a API nomeia a coluna: título próprio, nome do campo, nome amigável do catálogo. */
export function columnInfo(
  definition: Definition,
  column: { key: string; title?: string | null },
  lookup: TableLookup,
): ColumnInfo {
  const dataset = mainDataset(definition)
  const field = dataset.fields.find((f) => f.key === column.key)
  if (field) {
    const ref = tableOf(dataset, field.ref.table)
    const catalogColumn = ref ? lookup(ref)?.columns.find((c) => c.name === field.ref.column) : undefined
    const catalogName = catalogColumn ? shownName(catalogColumn) : field.ref.column
    const defaultTitle = field.label || catalogName
    return {
      key: column.key,
      title: column.title || defaultTitle,
      defaultTitle,
      type: catalogColumn?.logical_type ?? null,
      origin: [...pathTo(dataset, field.ref.table, lookup), catalogName],
      calculated: false,
    }
  }
  const calculated = dataset.calculated?.find((c) => c.key === column.key)
  const defaultTitle = calculated?.label || column.key
  return {
    key: column.key,
    title: column.title || defaultTitle,
    defaultTitle,
    type: null,
    origin: [calculated ? 'Cálculo' : 'Campo', defaultTitle],
    calculated: true,
  }
}

const AGGREGATE_DEFAULTS: Record<string, string> = {
  count: 'Quantidade',
  count_distinct: 'Quantidade (sem repetir)',
  sum: 'Soma',
  avg: 'Média',
  min: 'Menor',
  max: 'Maior',
}

export function aggregateLabel(dataset: Dataset, key: string): string {
  const aggregate = dataset.aggregates?.find((a) => a.key === key)
  return aggregate ? aggregate.label || AGGREGATE_DEFAULTS[aggregate.fn] || key : key
}

export interface RefInfo {
  /** Nome amigável do campo ("Nome do departamento"). */
  label: string
  type: LogicalType | null
  /** Caminho: ["Colaboradores", "Departamento", "Nome do departamento"]. */
  origin: string[]
  /** Id do campo no catálogo (para buscar os valores que existem no banco). */
  columnId: string | null
}

/** Campo usado num filtro (qualquer campo alcançável pelas ligações, não só colunas da tabela). */
export function refInfo(dataset: Dataset, ref: { table: string; column: string }, lookup: TableLookup): RefInfo {
  const table = tableOf(dataset, ref.table)
  const column = table ? lookup(table)?.columns.find((c) => c.name === ref.column) : undefined
  const label = column ? shownName(column) : ref.column
  return {
    label,
    type: column?.logical_type ?? null,
    origin: [...pathTo(dataset, ref.table, lookup), label],
    columnId: column?.id ?? null,
  }
}
