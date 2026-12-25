import type { ComponentProps } from 'react'

import { cn } from '@/lib/utils'

/** Campo de texto; aceita `ref` (React 19: `ref` é uma prop como as outras). */
export function Input({ className, ...props }: ComponentProps<'input'>) {
  return (
    <input
      className={cn(
        'h-9 w-full rounded-lg border border-slate-200 bg-surface px-3 text-sm text-slate-900 hover:border-slate-300',
        'placeholder:text-slate-400 focus-visible:border-brand-500 focus-visible:outline-2',
        'focus-visible:outline-brand-100 disabled:cursor-not-allowed disabled:bg-slate-100',
        'aria-invalid:border-red-500',
        className,
      )}
      {...props}
    />
  )
}
