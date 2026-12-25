/**
 * O que uma condição de filtro mostra: o campo (pelo catálogo) ou o cálculo do relatório (pela
 * chave — ex.: a idade, os dias até o aniversário), com o tipo do resultado da conta.
 */

import { exprType } from './calculations'
import { type Definition, mainDataset } from './definition'
import { type Condition, type FieldType, asFieldType } from './filters'
import { type RefInfo, type TableLookup, refInfo } from './resolve'

export function conditionInfo(definition: Definition, condition: Condition, lookup: TableLookup): RefInfo {
  const dataset = mainDataset(definition)
  if (condition.calc) {
    const calculated = dataset.calculated?.find((c) => c.key === condition.calc)
    const label = calculated?.label ?? condition.calc
    const type = calculated ? exprType(calculated.expr, dataset, lookup, definition.data.parameters) : null
    return { label, type, origin: ['Cálculos do relatório', label], columnId: null }
  }
  return condition.field ? refInfo(dataset, condition.field, lookup) : { label: '?', type: null, origin: [], columnId: null }
}

export interface CalcChoice {
  key: string
  label: string
  type: FieldType
}

/** Os cálculos do relatório que dão para filtrar (com um tipo conhecido). */
export function calcChoices(definition: Definition, lookup: TableLookup): CalcChoice[] {
  const dataset = mainDataset(definition)
  return (dataset.calculated ?? []).flatMap((calculated) => {
    const type = exprType(calculated.expr, dataset, lookup, definition.data.parameters)
    return type ? [{ key: calculated.key, label: calculated.label ?? calculated.key, type: asFieldType(type) }] : []
  })
}
