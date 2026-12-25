import type { ReactNode } from 'react'

import { LogoWordmark } from '@/components/brand/Logo'
import { LoginShowcase } from '@/features/auth/showcase/LoginShowcase'

/**
 * Moldura das telas públicas de acesso (login, cadastro, confirmação, senha, convite): a vitrine em
 * 3D à esquerda (no celular, uma faixa no topo) e o formulário à direita. Abrem no escuro (ver
 * `themeForPath` em `lib/theme.ts`).
 */
export function AuthLayout({
  title,
  description,
  children,
  footer,
  hideTitle = false,
}: {
  title: string
  description?: ReactNode
  children: ReactNode
  footer?: ReactNode
  /** O título fica só para leitores de tela (o login mostra direto o formulário). */
  hideTitle?: boolean
}) {
  return (
    <div className="grid min-h-svh bg-surface lg:grid-cols-[minmax(0,1fr)_clamp(25rem,30vw,30rem)]">
      <LoginShowcase className="h-80 px-4 py-5 sm:px-6 lg:sticky lg:top-0 lg:h-svh lg:px-12 lg:pt-8 lg:pb-10" />
      <main className="flex flex-col border-t border-slate-200 bg-surface px-4 pt-10 pb-6 sm:px-10 lg:border-t-0 lg:border-l lg:pt-8">
        <section aria-labelledby="auth-title" className="mx-auto flex w-full max-w-[21.25rem] flex-1 flex-col lg:justify-center">
          <span role="img" aria-label="RelatAI" className="mb-10 self-center">
            <LogoWordmark size="lg" />
          </span>
          {hideTitle ? (
            <h1 id="auth-title" className="sr-only">
              {title}
            </h1>
          ) : (
            <div className="mb-7 flex flex-col gap-1.5">
              <h1 id="auth-title" className="text-[1.75rem] leading-tight font-semibold tracking-[-0.025em] text-slate-950">
                {title}
              </h1>
              {description && <p className="text-sm text-slate-500">{description}</p>}
            </div>
          )}
          {children}
          {footer && <div className="mt-6 text-sm text-slate-600">{footer}</div>}
        </section>
        <p className="mt-10 text-center text-xs text-slate-400">© {new Date().getFullYear()} RelatAI</p>
      </main>
    </div>
  )
}
