import { Plus, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'

import type { Highlight, HighlightOperator, Tone } from './definition'
import type { FieldType, Scalar } from './filters'
import { ValueInput } from './ValueInput'

const TONES: [Tone, string][] = [
  ['red', 'Vermelho'],
  ['green', 'Verde'],
  ['amber', 'Laranja'],
  ['blue', 'Azul'],
]

const ORDERED: [HighlightOperator, string][] = [
  ['greater_than', 'maior que'],
  ['greater_or_equal', 'maior ou igual a'],
  ['less_than', 'menor que'],
  ['less_or_equal', 'menor ou igual a'],
  ['between', 'entre'],
]
const COMMON: [HighlightOperator, string][] = [
  ['equals', 'igual a'],
  ['not_equals', 'diferente de'],
  ['is_empty', 'vazio'],
]

function operatorsFor(type: FieldType): [HighlightOperator, string][] {
  if (type === 'text') return [...COMMON.slice(0, 2), ['contains', 'contém'], COMMON[2]!]
  if (type === 'boolean') return COMMON
  return [...ORDERED, ...COMMON]
}

/** Cor conforme o valor: “salários acima de 10 mil em vermelho” (a primeira regra que valer). */
export function Highlights({ type, value, onChange }: { type: FieldType; value: Highlight[]; onChange: (rules: Highlight[]) => void }) {
  const operators = operatorsFor(type)
  const update = (index: number, patch: Partial<Highlight>) => onChange(value.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)))
  return (
    <div className="flex flex-col gap-2 text-sm">
      <span className="font-medium text-slate-700">Destacar valores</span>
      {value.length === 0 && <span className="text-xs text-slate-500">Pinte a célula conforme o valor (ex.: acima de 10.000 em vermelho).</span>}
      {value.map((rule, index) => {
        const pair = Array.isArray(rule.value) ? rule.value : [rule.value ?? null, null]
        return (
          <div key={index} className="flex flex-col gap-1.5 rounded-md border border-slate-200 p-2" aria-label={`Regra de destaque ${index + 1}`}>
            <div className="flex gap-1.5">
              <Select
                aria-label="Quando o valor for"
                value={rule.operator}
                onChange={(e) => {
                  const operator = e.target.value as HighlightOperator
                  const first = Array.isArray(rule.value) ? rule.value[0] : rule.value
                  update(index, { operator, value: operator === 'is_empty' ? null : operator === 'between' ? [first as Scalar as string, first as string] : (first ?? null) })
                }}
              >
                {operators.map(([operator, label]) => (
                  <option key={operator} value={operator}>
                    {label}
                  </option>
                ))}
              </Select>
              <Select aria-label="Cor" value={rule.tone} onChange={(e) => update(index, { tone: e.target.value as Tone })}>
                {TONES.map(([tone, label]) => (
                  <option key={tone} value={tone}>
                    {label}
                  </option>
                ))}
              </Select>
              <Button variant="ghost" size="sm" aria-label="Remover regra" onClick={() => onChange(value.filter((_, i) => i !== index))}>
                <Trash2 aria-hidden className="size-3.5" />
              </Button>
            </div>
            {rule.operator !== 'is_empty' &&
              (rule.operator === 'between' ? (
                <div className="grid grid-cols-2 gap-1.5">
                  <ValueInput type={type} label="Valor: de" value={(pair[0] as Scalar | null) ?? null} onChange={(v) => update(index, { value: [v as string, pair[1] as string] })} />
                  <ValueInput type={type} label="Valor: até" value={(pair[1] as Scalar | null) ?? null} onChange={(v) => update(index, { value: [pair[0] as string, v as string] })} />
                </div>
              ) : (
                <ValueInput type={type === 'boolean' ? 'boolean' : type} label="Valor" value={Array.isArray(rule.value) ? null : ((rule.value as Scalar | null) ?? null)} onChange={(v) => update(index, { value: v })} />
              ))}
          </div>
        )
      })}
      {value.length < 5 && (
        <Button
          variant="ghost"
          size="sm"
          className="self-start"
          onClick={() => onChange([...value, { operator: operators[0]![0], value: null, tone: 'red' }])}
        >
          <Plus aria-hidden className="size-3.5" /> Regra de cor
        </Button>
      )}
    </div>
  )
}
