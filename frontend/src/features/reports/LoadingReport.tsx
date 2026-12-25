import { Check, Circle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { plural } from '@/features/catalog/labels'
import { cn } from '@/lib/utils'

import type { Progress, Stage } from './progress'

const STEPS: { stage: Stage; label: string }[] = [
  { stage: 'checking', label: 'Conferir o relatório' },
  { stage: 'counting', label: 'Contar os registros' },
  { stage: 'reading', label: 'Ler os registros' },
  { stage: 'totals', label: 'Calcular subtotais e totais' },
  { stage: 'building', label: 'Montar o relatório' },
  { stage: 'receiving', label: 'Receber os registros' },
]

const count = (n: number) => n.toLocaleString('pt-BR')

function current(progress: Progress | null): string {
  if (!progress) return 'Começando…'
  const { stage, done, total, records } = progress
  switch (stage) {
    case 'checking':
      return 'Conferindo o relatório…'
    case 'counting':
      return 'Contando os registros no banco de dados…'
    case 'reading': {
      const found = records !== null && total !== null && records > total ? ` (de ${count(records)} encontrados)` : ''
      return total ? `Lendo os registros: ${count(done ?? 0)} de ${count(total)}${found}` : 'Lendo os registros…'
    }
    case 'totals':
      return records !== null ? `Calculando subtotais e totais de ${plural(records, 'registro', 'registros')}…` : 'Calculando subtotais e totais…'
    case 'building':
      return 'Montando o relatório…'
    case 'receiving':
      return total ? `Recebendo os registros: ${count(done ?? 0)} de ${count(total)}` : 'Recebendo os registros…'
  }
}

function useElapsed(): number {
  const [started] = useState(() => Date.now())
  const [now, setNow] = useState(started)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  return Math.floor((now - started) / 1000)
}

/** Tela de carregamento com o andamento real (etapas, porcentagem e números do banco). */
export function LoadingReport({ progress, onCancel }: { progress: Progress | null; onCancel?: () => void }) {
  const elapsed = useElapsed()
  const percent = progress?.percent ?? 0
  const at = STEPS.findIndex((step) => step.stage === progress?.stage)
  const datasets = progress && progress.datasets > 1 ? ` · conjunto ${progress.dataset} de ${progress.datasets}` : ''
  return (
    <section
      aria-label="Gerando o relatório"
      className="mx-auto flex w-full max-w-lg flex-col gap-5 rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-base font-semibold text-ink">Gerando o relatório</h2>
        <span className="text-xs text-slate-500 tabular-nums">{elapsed > 0 ? `há ${elapsed} s` : ''}</span>
      </div>

      <div className="flex flex-col gap-2">
        <div className="flex items-baseline justify-between gap-3">
          <p aria-live="polite" className="min-w-0 text-sm text-slate-700">
            {current(progress)}
            {datasets}
          </p>
          <span className="text-2xl font-semibold text-brand-700 tabular-nums">{percent}%</span>
        </div>
        <div
          role="progressbar"
          aria-label="Andamento"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="h-2 overflow-hidden rounded-full bg-slate-100"
        >
          <div className="h-full rounded-full bg-brand-600 transition-[width] duration-500 ease-out" style={{ width: `${percent}%` }} />
        </div>
      </div>

      <ol aria-label="Etapas" className="flex flex-col gap-2 text-sm">
        {STEPS.map((step, index) => {
          const state = at === -1 ? 'todo' : index < at ? 'done' : index === at ? 'now' : 'todo'
          return (
            <li key={step.stage} aria-current={state === 'now' ? 'step' : undefined} className="flex items-center gap-2.5">
              {state === 'done' ? (
                <Check aria-label="Concluída" className="size-4 text-brand-700" />
              ) : state === 'now' ? (
                <Spinner />
              ) : (
                <Circle aria-hidden className="size-4 text-slate-300" />
              )}
              <span className={cn(state === 'done' ? 'text-slate-500' : state === 'now' ? 'font-medium text-ink' : 'text-slate-400')}>
                {step.label}
              </span>
            </li>
          )
        })}
      </ol>

      {onCancel && (
        <div className="flex justify-end">
          <Button variant="secondary" size="sm" onClick={onCancel}>
            Cancelar
          </Button>
        </div>
      )}
    </section>
  )
}

/**
 * Enquanto o relatório é gerado: o sistema fica bloqueado nesta aba (nada de mexer em outra coisa
 * no meio) e, se demorar, a tela de carregamento aparece no centro, com “Cancelar” (Esc também).
 * Só esta aba: outras abas, sessões e pessoas seguem normais.
 */
export function LoadingOverlay({ progress, visible, onCancel }: { progress: Progress | null; visible: boolean; onCancel: () => void }) {
  const cancelButton = useRef<HTMLDivElement>(null)
  const cancel = useRef(onCancel)
  useEffect(() => {
    cancel.current = onCancel
  })
  useEffect(() => {
    // O resto do sistema fica inerte (sem clique, teclado ou foco) enquanto gera.
    const root = document.getElementById('root')
    root?.setAttribute('inert', '')
    ;(document.activeElement as HTMLElement | null)?.blur()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') cancel.current()
    }
    document.addEventListener('keydown', onKey)
    return () => {
      root?.removeAttribute('inert')
      document.removeEventListener('keydown', onKey)
    }
  }, [])
  useEffect(() => {
    if (visible) cancelButton.current?.querySelector('button')?.focus()
  }, [visible])
  return createPortal(
    <div
      role={visible ? 'dialog' : undefined}
      aria-modal={visible || undefined}
      aria-label={visible ? 'Gerando o relatório' : undefined}
      className={cn(
        'fixed inset-0 z-50 flex items-center justify-center p-4 transition-colors duration-200',
        visible ? 'bg-black/40 backdrop-blur-[1px]' : 'bg-transparent',
      )}
    >
      {visible && (
        <div ref={cancelButton} className="w-full max-w-lg">
          <LoadingReport progress={progress} onCancel={onCancel} />
        </div>
      )}
    </div>,
    document.body,
  )
}
