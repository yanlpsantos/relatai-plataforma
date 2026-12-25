import { ImageOff } from 'lucide-react'

import { cn } from '@/lib/utils'

import { useImageUrl } from './api'

const JUSTIFY = { left: 'justify-start', center: 'justify-center', right: 'justify-end' } as const

/** Imagem da biblioteca dentro do relatório (largura em % da área útil da página). */
export function ReportImage({
  imageId,
  widthPct,
  align,
  alt,
  className,
}: {
  imageId: string
  widthPct: number
  align: 'left' | 'center' | 'right'
  alt: string | null | undefined
  className?: string
}) {
  const url = useImageUrl(imageId)
  return (
    <div className={cn('my-1 flex', JUSTIFY[align], className)}>
      <div style={{ width: `${widthPct}%` }}>
        {url.data ? (
          <img src={url.data} alt={alt ?? ''} className="block h-auto w-full" />
        ) : (
          <div
            role={url.isError ? 'img' : undefined}
            aria-label={url.isError ? 'Imagem indisponível' : undefined}
            className="flex aspect-[3/1] w-full items-center justify-center rounded bg-slate-100 text-slate-400"
          >
            {url.isError && <ImageOff aria-hidden className="size-5" />}
          </div>
        )}
      </div>
    </div>
  )
}
