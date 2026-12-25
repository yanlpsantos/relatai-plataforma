import { useEffect, useId, useRef, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

/** Janelas abertas, da de baixo para a de cima: o Esc fecha só a de cima. */
const open: string[] = []

/**
 * Janela por cima da tela: foco vai para dentro ao abrir e volta ao sair; Esc fecha (quando
 * `onClose` é dado). O conteúdo atrás fica inerte para teclado e leitores de tela.
 */
export function Dialog({
  title,
  description,
  onClose,
  size = 'md',
  children,
}: {
  title: string
  description?: ReactNode
  onClose?: () => void
  /** `wide`: janela grande de trabalho (altura fixa; o conteúdo rola por dentro). */
  size?: 'md' | 'lg' | 'wide'
  children: ReactNode
}) {
  const titleId = useId()
  const panel = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  })

  // A janela não encolhe depois de aberta (ex.: uma busca que acha menos coisas, outra aba):
  // fica na maior altura que já teve, até o limite da tela. Crescer pode (conteúdo que chegou).
  useEffect(() => {
    const element = panel.current
    if (!element || typeof ResizeObserver === 'undefined') return
    let tallest = 0
    const observer = new ResizeObserver(() => {
      const height = element.getBoundingClientRect().height
      if (height <= tallest) return
      tallest = height
      element.style.minHeight = `min(${Math.ceil(height)}px, 88svh)`
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const first = panel.current?.querySelector<HTMLElement>('input, textarea, select, button:not([disabled])')
    ;(first ?? panel.current)?.focus()
    open.push(titleId)
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && open.at(-1) === titleId) close.current?.()
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      open.splice(open.indexOf(titleId), 1)
      previous?.focus?.()
    }
  }, [titleId])

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden className="absolute inset-0 bg-black/20 dark:bg-black/60" onClick={onClose} />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn(
          'relative flex w-full flex-col gap-4 overscroll-contain rounded-2xl border border-slate-200 bg-white shadow-2xl outline-none',
          size === 'wide'
            ? 'max-h-[min(88svh,52rem)] min-h-[min(26rem,88svh)] max-w-5xl gap-0 p-0'
            : size === 'lg'
              ? 'max-h-[88svh] max-w-2xl p-6'
              : 'max-w-md p-6',
        )}
      >
        <div className={cn('flex flex-col gap-1', size === 'wide' && 'border-b border-slate-200 px-6 pt-5 pb-4 pr-16')}>
          <h2 id={titleId} className="text-lg font-semibold">
            {title}
          </h2>
          {description && <div className="text-sm text-slate-600">{description}</div>}
        </div>
        {children}
      </div>
    </div>
  )
}
