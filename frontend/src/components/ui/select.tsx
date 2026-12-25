import type { SelectHTMLAttributes } from 'react'

import { cn } from '@/lib/utils'

/** Lista de opções nativa (boa no celular), com o mesmo visual do `Input`. */
export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        'h-9 w-full rounded-lg border border-slate-200 bg-surface px-3 text-sm text-slate-900 hover:border-slate-300',
        'focus-visible:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-100',
        'disabled:cursor-not-allowed disabled:bg-slate-100 aria-invalid:border-red-500',
        className,
      )}
      {...props}
    />
  )
}
