import { useState } from 'react'

import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { DateInput } from '@/features/reports/DateInput'
import { cn } from '@/lib/utils'

import type { FieldType, Scalar } from './filters'
import { displayValue, parseValue } from './values'

const PLACEHOLDERS: Partial<Record<FieldType, string>> = {
  datetime: 'DD/MM/AAAA HH:MM',
  time: 'HH:MM',
  decimal: 'Ex.: 1.234,56',
  integer: 'Ex.: 1500',
}

const ERRORS: Partial<Record<FieldType, string>> = {
  integer: 'Use um número inteiro, ex.: 1500.',
  decimal: 'Use vírgula nas casas decimais, ex.: 1.234,56.',
  date: 'Use uma data válida, DD/MM/AAAA.',
  datetime: 'Use DD/MM/AAAA HH:MM.',
  time: 'Use HH:MM.',
}

/**
 * Um valor fixo no formato brasileiro. O que a pessoa digita fica no campo enquanto não é um valor
 * válido (o documento guarda null); desfazer/refazer de fora atualiza o campo.
 */
export function ValueInput({
  type,
  value,
  onChange,
  label,
  className,
}: {
  type: FieldType
  value: Scalar | null | undefined
  onChange: (value: Scalar | null) => void
  label: string
  className?: string
}) {
  const [text, setText] = useState(() => displayValue(type, value))
  const [seen, setSeen] = useState(value)
  if (!Object.is(seen, value)) {
    // Mudou por fora (desfazer, lista do banco): mostra o valor novo, a não ser que seja o digitado.
    setSeen(value)
    if (parseValue(type, text) !== value) setText(displayValue(type, value))
  }
  const invalid = text.trim() !== '' && parseValue(type, text) === undefined

  if (type === 'boolean') {
    return (
      <Select aria-label={label} value={value === null || value === undefined ? '' : String(value)} onChange={(e) => onChange(e.target.value === 'true')} className={className}>
        <option value="true">Sim</option>
        <option value="false">Não</option>
      </Select>
    )
  }

  const update = (next: string) => {
    setText(next)
    const parsed = parseValue(type, next)
    onChange(parsed === undefined ? null : parsed)
  }
  return (
    <div className={cn('flex min-w-0 flex-col gap-1', className)}>
      {type === 'date' ? (
        <DateInput aria-label={label} aria-invalid={invalid || undefined} value={text} onChange={update} label={label} />
      ) : (
        <Input
          aria-label={label}
          aria-invalid={invalid || undefined}
          value={text}
          onChange={(e) => update(e.target.value)}
          placeholder={PLACEHOLDERS[type]}
          inputMode={type === 'integer' || type === 'decimal' ? 'decimal' : undefined}
          maxLength={1000}
        />
      )}
      {invalid && <span className="text-xs text-red-700">{ERRORS[type] ?? 'Valor inválido.'}</span>}
    </div>
  )
}

/** “É um destes”: um valor por linha. */
export function ListValueInput({
  type,
  value,
  onChange,
  label,
}: {
  type: FieldType
  value: Scalar[] | null | undefined
  onChange: (value: Scalar[]) => void
  label: string
}) {
  const join = (list: Scalar[] | null | undefined) => (list ?? []).map((v) => displayValue(type, v)).join('\n')
  const parse = (raw: string) => raw.split('\n').map((line) => line.trim()).filter(Boolean).map((line) => parseValue(type, line))
  const [text, setText] = useState(() => join(value))
  const [seen, setSeen] = useState(value)
  if (seen !== value) {
    setSeen(value)
    if (JSON.stringify(parse(text)) !== JSON.stringify(value ?? [])) setText(join(value))
  }
  const parsed = parse(text)
  const invalid = parsed.some((v) => v === undefined)
  return (
    <div className="flex flex-col gap-1">
      <textarea
        aria-label={label}
        aria-invalid={invalid || undefined}
        value={text}
        rows={3}
        onChange={(e) => {
          setText(e.target.value)
          onChange(parse(e.target.value).filter((v): v is Scalar => v !== undefined && v !== null))
        }}
        className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm shadow-xs focus-visible:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-100 aria-invalid:border-red-500"
      />
      <span className={cn('text-xs', invalid ? 'text-red-700' : 'text-slate-500')}>
        {invalid ? (ERRORS[type] ?? 'Algum valor é inválido.') : 'Um valor por linha.'}
      </span>
    </div>
  )
}
