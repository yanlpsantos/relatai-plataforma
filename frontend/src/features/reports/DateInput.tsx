import { CalendarDays } from 'lucide-react'
import { useRef } from 'react'

import { Input } from '@/components/ui/input'

import { formatDate, parseDate } from './answers'

interface ControlProps {
  id?: string
  'aria-invalid'?: boolean
  'aria-describedby'?: string
  'aria-label'?: string
}

/** Data em DD/MM/AAAA, com um calendário do navegador para quem prefere escolher. */
export function DateInput({
  value,
  onChange,
  label,
  ...control
}: ControlProps & { value: string; onChange: (value: string) => void; label: string }) {
  const picker = useRef<HTMLInputElement>(null)
  return (
    <div className="relative">
      <Input
        {...control}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        inputMode="numeric"
        placeholder="DD/MM/AAAA"
        autoComplete="off"
        className="pr-10"
      />
      <input
        ref={picker}
        type="date"
        tabIndex={-1}
        aria-hidden
        value={parseDate(value.trim()) ?? ''}
        onChange={(e) => e.target.value && onChange(formatDate(e.target.value))}
        className="pointer-events-none absolute right-0 bottom-0 size-px opacity-0"
      />
      <button
        type="button"
        aria-label={`Escolher no calendário: ${label}`}
        onClick={() => picker.current?.showPicker?.()}
        className="absolute top-1/2 right-1 flex size-8 -translate-y-1/2 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <CalendarDays aria-hidden className="size-4" />
      </button>
    </div>
  )
}
