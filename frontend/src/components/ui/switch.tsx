import { cn } from '@/lib/utils'

/** Liga/desliga acessível (role="switch"). O rótulo vem de fora, via `aria-label` ou `aria-labelledby`. */
export function Switch({
  checked,
  onChange,
  disabled,
  className,
  ...aria
}: {
  checked: boolean
  onChange: (checked: boolean) => void
  disabled?: boolean
  className?: string
  'aria-label'?: string
  'aria-labelledby'?: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-[1.125rem] w-8 shrink-0 items-center rounded-full transition-colors',
        'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500',
        'disabled:cursor-not-allowed disabled:opacity-60',
        checked ? 'bg-switch' : 'bg-slate-300 dark:bg-slate-400',
        className,
      )}
      {...aria}
    >
      <span
        aria-hidden
        className={cn(
          'inline-block size-3.5 rounded-full bg-surface transition-transform',
          checked ? 'translate-x-4' : 'translate-x-0.5',
        )}
      />
    </button>
  )
}
