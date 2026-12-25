import { type CalcSpec, explainExpr, exprType, recognize } from './calculations'
import { type Definition, mainDataset } from './definition'
import type { FieldType } from './filters'
import { columnInfo, refInfo, type TableLookup } from './resolve'

/** Um campo ou cálculo do conjunto (o que dá para agrupar, ordenar, totalizar ou formatar). */
export interface OutputInfo {
  key: string
  /** Nome que a pessoa vê, com o caminho quando vem de uma ligação. */
  label: string
  type: FieldType | null
  calculated: boolean
  /** Modelo do assistente (null se o cálculo foi feito fora do editor). */
  spec: CalcSpec | null
  /** A conta do cálculo em português (null num campo). */
  formula: string | null
}

export function outputInfo(definition: Definition, key: string, lookup: TableLookup): OutputInfo | null {
  const dataset = mainDataset(definition)
  const field = dataset.fields.find((f) => f.key === key)
  if (field) {
    const info = columnInfo(definition, { key }, lookup)
    const via = info.origin.slice(1, -1)
    const type = info.type && info.type !== 'binary' && info.type !== 'other' ? info.type : null
    return {
      key,
      label: via.length > 0 ? `${info.defaultTitle} (${via.join(' › ')})` : info.defaultTitle,
      type,
      calculated: false,
      spec: null,
      formula: null,
    }
  }
  const calculated = dataset.calculated?.find((c) => c.key === key)
  if (!calculated) return null
  return {
    key,
    label: calculated.label || key,
    type: exprType(calculated.expr, dataset, lookup, definition.data.parameters),
    calculated: true,
    spec: recognize(calculated.expr),
    formula: explainExpr(
      calculated.expr,
      (ref) => refInfo(dataset, ref, lookup).label,
      (param) => definition.data.parameters.find((p) => p.key === param)?.label ?? param,
    ),
  }
}

/** Campos e cálculos do conjunto, na ordem: primeiro os campos, depois os cálculos. */
export function rowOutputs(definition: Definition, lookup: TableLookup): OutputInfo[] {
  const dataset = mainDataset(definition)
  return [...dataset.fields.map((f) => f.key), ...(dataset.calculated ?? []).map((c) => c.key)]
    .map((key) => outputInfo(definition, key, lookup))
    .filter((info): info is OutputInfo => info !== null)
}
