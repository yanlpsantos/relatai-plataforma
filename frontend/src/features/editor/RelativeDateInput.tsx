import { useState } from 'react'

import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'

import { type FieldType, type FilterValue, type RelativeKind, type Scalar, RELATIVE_LABELS, isRelative } from './filters'
import { ValueInput } from './ValueInput'

/** Escolhas da lista: data fixa, hoje, há/daqui a N dias e os começos e fins de período. */
const AGO = 'ago'
const AHEAD = 'ahead'
const FIXED = 'fixed'

function choiceOf(value: FilterValue | null | undefined): string {
  if (!isRelative(value)) return FIXED
  const days = value.days ?? 0
  if (value.relative === 'today' && days < 0) return AGO
  if (value.relative === 'today' && days > 0) return AHEAD
  return value.relative
}

/**
 * Valor de um filtro de data: uma data fixa ou uma que acompanha o dia em que o relatório roda
 * (“hoje”, “há 90 dias”, “início do ano passado”) — inclusive nos agendamentos.
 */
export function RelativeDateInput({
  type,
  value,
  onChange,
  label,
}: {
  type: FieldType
  value: FilterValue | null | undefined
  onChange: (value: FilterValue | null) => void
  label: string
}) {
  // “Há … dias” com o número apagado ainda é “há … dias” (o documento guarda hoje + 0).
  const [counting, setCounting] = useState<string | null>(null)
  const derived = choiceOf(value)
  const choice = counting && isRelative(value) && value.relative === 'today' && (derived === 'today' || derived === counting) ? counting : derived
  const days = isRelative(value) ? Math.abs(value.days ?? 0) : 0
  const pick = (next: string) => {
    setCounting(next === AGO || next === AHEAD ? next : null)
    if (next === FIXED) onChange(null)
    else if (next === AGO) onChange({ relative: 'today', days: -(days || 30) })
    else if (next === AHEAD) onChange({ relative: 'today', days: days || 30 })
    else onChange({ relative: next as RelativeKind })
  }
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <Select aria-label={`${label}: qual data`} value={choice} onChange={(e) => pick(e.target.value)}>
        <option value={FIXED}>Data fixa</option>
        <option value="today">Hoje</option>
        <option value={AGO}>Há … dias</option>
        <option value={AHEAD}>Daqui a … dias</option>
        {(Object.keys(RELATIVE_LABELS) as RelativeKind[])
          .filter((kind) => kind !== 'today')
          .map((kind) => (
            <option key={kind} value={kind}>
              {RELATIVE_LABELS[kind]}
            </option>
          ))}
      </Select>
      {choice === FIXED && <ValueInput type={type} label={label} value={(value as Scalar | null | undefined) ?? null} onChange={onChange} />}
      {(choice === AGO || choice === AHEAD) && (
        <Input
          aria-label={`${label}: quantos dias`}
          inputMode="numeric"
          value={days ? String(days) : ''}
          onChange={(e) => {
            const count = Math.min(36600, Number.parseInt(e.target.value.replace(/\D/g, '') || '0', 10))
            onChange({ relative: 'today', days: choice === AGO ? -count : count })
          }}
        />
      )}
    </div>
  )
}
