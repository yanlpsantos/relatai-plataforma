import { MoreHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'

import { useMenu } from '@/components/ui/use-menu'
import { cn } from '@/lib/utils'

export interface RowMenuItem {
  label: string
  onSelect: () => void
  icon?: ReactNode
  disabled?: boolean
  /** Explica por que está desligado (vira dica). */
  hint?: string
  danger?: boolean
}

/** “⋯” no fim de uma linha: as ações menos usadas ficam aqui, fora da vista. */
export function RowMenu({ label, items }: { label: string; items: RowMenuItem[] }) {
  const { open, setOpen, root } = useMenu()
  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-label={label}
        title="Mais ações"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex size-8 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-ink/5 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <MoreHorizontal aria-hidden className="size-4" />
      </button>
      {open && (
        <div role="menu" aria-label={label} className="absolute right-0 z-30 mt-1 w-52 rounded-xl border border-slate-200 bg-white p-1 shadow-lg">
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              title={item.disabled ? item.hint : undefined}
              onClick={() => {
                setOpen(false)
                item.onSelect()
              }}
              className={cn(
                'flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm outline-none hover:bg-slate-50 focus-visible:bg-slate-100 disabled:opacity-40 disabled:hover:bg-transparent',
                item.danger ? 'text-red-700' : 'text-slate-700',
              )}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
