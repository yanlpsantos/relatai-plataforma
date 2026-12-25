import type { HTMLAttributes } from 'react'

import { cn } from '@/lib/utils'

export type TagTint = 'red' | 'blue' | 'green' | 'yellow' | 'gray'

const TINTS: Record<TagTint, string> = {
  red: 'bg-tag-red-bg text-tag-red',
  blue: 'bg-tag-blue-bg text-tag-blue',
  green: 'bg-tag-green-bg text-tag-green',
  yellow: 'bg-tag-yellow-bg text-tag-yellow',
  gray: 'bg-tag-gray-bg text-tag-gray',
}

/** Etiqueta pastel em pílula (pastas, perfis, situação): letra pequena, em maiúsculas. */
export function Tag({ tint = 'gray', className, ...props }: HTMLAttributes<HTMLSpanElement> & { tint?: TagTint }) {
  return (
    <span
      className={cn(
        'inline-flex h-5 shrink-0 items-center gap-1 rounded-full px-2 text-[11px] font-semibold tracking-wide whitespace-nowrap uppercase',
        TINTS[tint],
        className,
      )}
      {...props}
    />
  )
}
