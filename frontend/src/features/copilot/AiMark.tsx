import { useId } from 'react'

import { cn } from '@/lib/utils'

/**
 * A marca da IA: uma estrela de quatro pontas com curvas finas e uma menor ao lado. `tone`:
 * `gradient` (degradê da IA), `current` (cor do texto — ex.: branca na bolinha). `thinking`: a
 * estrela pulsa devagar enquanto a IA trabalha.
 */
export function AiMark({
  className,
  tone = 'gradient',
  thinking = false,
}: {
  className?: string
  tone?: 'gradient' | 'current'
  thinking?: boolean
}) {
  const id = useId()
  const fill = tone === 'gradient' ? `url(#${id})` : 'currentColor'
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={cn('shrink-0', className)}>
      {tone === 'gradient' && (
        <defs>
          <linearGradient id={id} x1="2" y1="22" x2="22" y2="2" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="var(--ai-1)" />
            <stop offset="0.55" stopColor="var(--ai-2)" />
            <stop offset="1" stopColor="var(--ai-3)" />
          </linearGradient>
        </defs>
      )}
      <g className={thinking ? 'ai-breathe' : undefined} fill={fill}>
        <path d="M10 5.5C10.55 10.2 13.8 13.45 18.5 14C13.8 14.55 10.55 17.8 10 22.5C9.45 17.8 6.2 14.55 1.5 14C6.2 13.45 9.45 10.2 10 5.5Z" />
        <path d="M18.5 1.5C18.72 3.62 20.38 5.28 22.5 5.5C20.38 5.72 18.72 7.38 18.5 9.5C18.28 7.38 16.62 5.72 14.5 5.5C16.62 5.28 18.28 3.62 18.5 1.5Z" />
      </g>
    </svg>
  )
}
