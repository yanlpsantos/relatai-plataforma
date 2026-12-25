import { cn } from '@/lib/utils'

import type { ConnectorKind } from './types'

export function KindPicker({
  kinds,
  value,
  onChange,
}: {
  kinds: ConnectorKind[]
  value: string
  onChange: (kind: ConnectorKind) => void
}) {
  return (
    // Escolha única em botões encostados (fundo osso; o escolhido em branco), como no protótipo.
    <div
      role="radiogroup"
      aria-label="Tipo do banco de dados"
      className="inline-flex w-fit flex-wrap gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-0.5"
    >
      {kinds.map((kind) => {
        const selected = kind.kind === value
        return (
          <label
            key={kind.kind}
            className={cn(
              'flex h-[1.875rem] cursor-pointer items-center rounded-lg px-3 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-500',
              selected ? 'bg-surface font-medium text-slate-950 ring-1 ring-slate-200' : 'text-slate-500 hover:text-ink',
            )}
          >
            <input type="radio" name="kind" value={kind.kind} checked={selected} onChange={() => onChange(kind)} className="sr-only" />
            {kind.label}
          </label>
        )
      })}
    </div>
  )
}
