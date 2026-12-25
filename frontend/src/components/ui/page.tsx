import type { LucideIcon } from 'lucide-react'
import type { HTMLAttributes, ReactNode } from 'react'

import { cn } from '@/lib/utils'

/*
 * Peças de página do visual “Papel”: título grande à
 * esquerda com as ações à direita, propriedades “rótulo | valor” no estilo documento e seções
 * separadas por uma linha fina.
 */

/** Título da página (40 px), subtítulo e ações alinhadas embaixo, à direita. */
export function PageHeader({
  title,
  subtitle,
  actions,
  className,
}: {
  title: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  className?: string
}) {
  return (
    <header className={cn('flex flex-wrap items-end justify-between gap-x-6 gap-y-4', className)}>
      <div className="min-w-0">
        <h1 className="text-3xl leading-[1.1] font-semibold tracking-[-0.03em] text-slate-950 sm:text-[2.5rem]">{title}</h1>
        {subtitle && <p className="mt-2.5 max-w-[60ch] text-base text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}

/** Lista de propriedades no estilo documento (`form`: com linhas entre elas, para formulários). */
export function PropList({ form = false, className, ...props }: HTMLAttributes<HTMLDivElement> & { form?: boolean }) {
  return <div className={cn('flex flex-col', form && 'divide-y divide-slate-200', className)} {...props} />
}

/** Uma propriedade: ícone + rótulo à esquerda (180 px), valor ou campo à direita. */
export function Prop({
  icon: Icon,
  label,
  labelId,
  children,
  className,
}: {
  icon: LucideIcon
  label: ReactNode
  /** Para ligar o campo ao rótulo (`aria-labelledby`). */
  labelId?: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={cn('grid gap-1 py-1 sm:grid-cols-[11.25rem_minmax(0,1fr)] sm:gap-4', className)}>
      <span id={labelId} className="flex min-h-9 items-center gap-2 text-sm text-slate-500">
        <Icon aria-hidden className="size-4 shrink-0" />
        {label}
      </span>
      <div className="flex min-h-9 min-w-0 flex-col items-start justify-center gap-2 text-sm text-ink">{children}</div>
    </div>
  )
}

/** Seção de página: linha fina em cima, título e conteúdo (largura de leitura). */
export function DocSection({
  title,
  description,
  titleId,
  children,
  className,
  wide = false,
}: {
  title: ReactNode
  description?: ReactNode
  titleId?: string
  children: ReactNode
  className?: string
  /** Sem limite de largura (tabelas). */
  wide?: boolean
}) {
  return (
    <section
      aria-labelledby={titleId}
      className={cn('flex flex-col gap-3.5 border-t border-slate-200 py-8', !wide && 'max-w-3xl', className)}
    >
      <div className="flex flex-col gap-1">
        <h2 id={titleId} className="text-lg font-semibold text-slate-950">
          {title}
        </h2>
        {description && <p className="text-sm text-slate-500">{description}</p>}
      </div>
      {children}
    </section>
  )
}

/**
 * Uma parte de formulário no estilo documento: o nome (e a explicação) numa coluna à esquerda, os
 * campos à direita, e uma linha fina separando as partes.
 */
export function FormSection({
  title,
  description,
  children,
  className,
}: {
  title: ReactNode
  description?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={cn('grid gap-3 border-t border-slate-200 py-6 sm:grid-cols-[13rem_minmax(0,1fr)] sm:gap-8', className)}>
      <div>
        <h2 className="text-[0.9375rem] font-semibold text-slate-950">{title}</h2>
        {description && <p className="mt-1 text-[0.8125rem] text-slate-500">{description}</p>}
      </div>
      <div className="flex max-w-xl min-w-0 flex-col gap-4">{children}</div>
    </section>
  )
}
