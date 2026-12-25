import { cn } from '@/lib/utils'

/**
 * Escolha única em botões encostados (fundo osso; o escolhido em branco), como no protótipo
 * “Papel”. Teclado: Tab chega ao grupo; cada opção é um botão (role="radio").
 */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  className,
  disabled,
  ...aria
}: {
  value: T
  options: readonly { value: T; label: string }[]
  onChange: (value: T) => void
  className?: string
  disabled?: boolean
  'aria-label'?: string
  'aria-labelledby'?: string
}) {
  return (
    <div
      role="radiogroup"
      className={cn('inline-flex flex-wrap gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-0.5', className)}
      {...aria}
    >
      {options.map((option) => {
        const on = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={disabled}
            onClick={() => onChange(option.value)}
            className={cn(
              'inline-flex h-[1.875rem] items-center rounded-lg px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-brand-500 disabled:opacity-60',
              on ? 'bg-surface font-medium text-slate-950 ring-1 ring-slate-200' : 'text-slate-500 hover:text-ink',
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
