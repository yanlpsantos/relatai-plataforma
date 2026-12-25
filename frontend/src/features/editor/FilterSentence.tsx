import type { ReactNode } from 'react'

import type { Definition } from './definition'
import {
  type Condition,
  type FilterGroup,
  type FilterValue,
  isRelative,
  relativeText,
  arity,
  asFieldType,
  operatorLabel,
  paramKeys,
  rootFilter,
} from './filters'
import { conditionInfo } from './conditionInfo'
import type { TableLookup } from './resolve'
import { displayValue } from './values'

function Strong({ children }: { children: ReactNode }) {
  return <strong className="font-medium text-ink">{children}</strong>
}

function ConditionText({ condition, definition, lookup }: { condition: Condition; definition: Definition; lookup: TableLookup }) {
  const info = conditionInfo(definition, condition, lookup)
  const type = asFieldType(info.type)
  const kind = arity(condition.operator)
  const params = paramKeys(condition)
  const show = (value: FilterValue | null | undefined) =>
    value === null || value === undefined || value === ''
      ? '…'
      : isRelative(value)
        ? relativeText(value)
        : type === 'boolean'
        ? value
          ? 'Sim'
          : 'Não'
        : type === 'text'
          ? `“${String(value)}”`
          : displayValue(type, value) || '…'
  let value: ReactNode = null
  if (kind !== 0) {
    if (params.length > 0) {
      const labels = params.map((key) => definition.data.parameters.find((p) => p.key === key)?.label ?? key)
      value = labels.map((label, index) => (
        <span key={label}>
          {index > 0 && ' e '}
          <em className="text-brand-800 not-italic">(parâmetro: {label})</em>
        </span>
      ))
    } else if (kind === 2) {
      const [first, last] = Array.isArray(condition.value) ? condition.value : []
      value = `${show(first ?? null)} e ${show(last ?? null)}`
    } else if (kind === 'list') {
      const list = Array.isArray(condition.value) ? condition.value : []
      value = list.length > 0 ? list.map(show).join(', ') : '…'
    } else value = show(Array.isArray(condition.value) ? null : condition.value)
  }
  return (
    <>
      <Strong>{info.label}</Strong> {operatorLabel(condition.operator, type)} {value}
    </>
  )
}

function GroupText({ group, definition, lookup, nested }: { group: FilterGroup; definition: Definition; lookup: TableLookup; nested: boolean }) {
  const joiner = group.op === 'and' ? ' e ' : ' ou '
  const parts = group.items.map((item, index) => (
    <span key={index}>
      {index > 0 && joiner}
      {item.type === 'group' ? (
        <GroupText group={item} definition={definition} lookup={lookup} nested />
      ) : (
        <ConditionText condition={item} definition={definition} lookup={lookup} />
      )}
    </span>
  ))
  return nested && group.items.length > 1 ? <>({parts})</> : <>{parts}</>
}

/** O filtro em uma frase: “Situação é igual a “ACTIVE” e Data de admissão está entre …”. */
export function FilterSentence({ definition, lookup }: { definition: Definition; lookup: TableLookup }) {
  return <GroupText group={rootFilter(definition)} definition={definition} lookup={lookup} nested={false} />
}
