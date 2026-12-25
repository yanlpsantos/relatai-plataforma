import { useMutation } from '@tanstack/react-query'
import { RotateCw } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { useWidePage } from '@/components/layout/page-width'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'

import { collectAnswers, initialDraft, type Draft } from './answers'
import { LoadingOverlay } from './LoadingReport'
import type { OnProgress, Progress } from './progress'
import { LookupContext } from './lookup'
import { QuestionsForm } from './QuestionsForm'
import { ReportView } from './ReportView'
import { runError } from './run-error'
import type { Lookup, Question, RenderedReport, RunInput } from './types'

/** Até aqui, o relatório aparece direto; demorando mais, a tela de carregamento com o andamento. */
const SLOW_MS = 800

/**
 * Perguntas + “Rodar” + o relatório pronto. Serve à tela de rodar (relatório salvo) e à prévia do
 * editor (documento não salvo): muda só a função que chama a API.
 */
export function ReportRunner({
  questions,
  run: runReport,
  bare = false,
  lookup,
  actions,
  back,
  onFormShown,
}: {
  questions: Question[]
  /** Gera o relatório; `onProgress` recebe o andamento real (tela de carregamento). */
  run: (input: RunInput, onProgress: OnProgress, signal: AbortSignal) => Promise<RenderedReport>
  /** A lupa das perguntas: onde pesquisar os registros do banco. */
  lookup?: Lookup
  /** Na barra do relatório pronto (ex.: exportar), com as respostas usadas nele. */
  actions?: (values: Record<string, unknown>) => ReactNode
  /** Na barra do relatório pronto, à esquerda (ex.: voltar à pasta). */
  back?: ReactNode
  /** Prévia do editor: as folhas na largura do painel. Sem isso, a tela do relatório pronto — a
   * folha inteira ocupa o espaço que sobra, sem rolar a página. */
  bare?: boolean
  /** Avisa quando o quadro de perguntas aparece ou some (a tela mostra o nome só com ele). */
  onFormShown?: (shown: boolean) => void
}) {
  // Andamento real da geração; a tela de carregamento só aparece se demorar (SLOW_MS).
  const [progress, setProgress] = useState<Progress | null>(null)
  // “Cancelar” aborta a requisição (o servidor para e pede ao banco para parar a consulta).
  const abort = useRef<AbortController | null>(null)
  const [cancelled, setCancelled] = useState(false)
  const run = useMutation({
    mutationFn: (input: RunInput) => {
      abort.current = new AbortController()
      return runReport(input, setProgress, abort.current.signal)
    },
  })
  // O último relatório pronto (cancelar uma nova geração volta para ele).
  const [result, setResult] = useState<RenderedReport | null>(null)
  // A execução (pelo horário em que começou) que já passou de SLOW_MS.
  const [slowRun, setSlowRun] = useState(0)
  const startedAt = run.isPending ? run.submittedAt : 0
  useEffect(() => {
    if (!startedAt) return
    const timer = setTimeout(() => setSlowRun(startedAt), SLOW_MS)
    return () => clearTimeout(timer)
  }, [startedAt])
  const slow = startedAt > 0 && slowRun === startedAt
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() =>
    Object.fromEntries(questions.map((q) => [q.key, initialDraft(q)])),
  )
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [lastValues, setLastValues] = useState<Record<string, unknown> | null>(null)
  // Depois de rodar, as perguntas saem de cena para destacar o relatório (na prévia, “Pré-visualizar”
  // de novo traz o quadro; na tela de rodar, “Rodar de novo”).
  const autoRan = useRef(false)

  const start = (values: Record<string, unknown>) => {
    setLastValues(values)
    setProgress(null)
    setCancelled(false)
    run.mutate(
      { values },
      {
        onSuccess: (report) => setResult(report),
        onError: (error) => {
          if (abort.current?.signal.aborted) {
            // Cancelado por quem rodou: volta para onde estava, sem erro.
            setCancelled(true)
            run.reset()
            return
          }
          setFieldErrors(runError(error).fields)
        },
      },
    )
  }

  const cancel = () => abort.current?.abort()

  const submit = () => {
    const { values, errors } = collectAnswers(questions, drafts)
    setFieldErrors(errors)
    if (Object.keys(errors).length === 0) start(values)
  }

  // Sem perguntas, não há o que esperar: roda ao abrir.
  useEffect(() => {
    if (questions.length === 0 && !autoRan.current) {
      autoRan.current = true
      start({})
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const error = run.isError ? runError(run.error) : null
  // Sem relatório ainda ou com erro: o quadro de perguntas aparece.
  const showForm = !result || Boolean(error)
  useEffect(() => onFormShown?.(showForm), [showForm, onFormShown])

  // “Rodar de novo” volta à tela de entrada do relatório, com os filtros como estavam (na tela de
  // rodar; a prévia usa “Pré-visualizar”).
  const again = (
    <Button
      variant="ghost"
      size="sm"
      onClick={() => {
        setResult(null)
        setCancelled(false)
        run.reset()
      }}
      disabled={run.isPending}
    >
      <RotateCw aria-hidden className="size-3.5" /> Rodar de novo
    </Button>
  )
  // Relatório pronto em foco: ocupa a altura que a tela der (ver `RunReportPage`).
  const focused = !bare && !showForm
  // Relatório largo (paisagem ou planilha): a tela usa toda a largura para a folha crescer.
  useWidePage(focused && result !== null && (result.page.output === 'excel' || result.page.orientation === 'landscape'))
  return (
    <div className={cn('flex flex-col gap-4', focused && 'min-h-0 flex-1')}>
      {showForm && (
        // Na tela de rodar, as perguntas numa seção com linha fina em cima (como no protótipo
        // “Papel”); na prévia do editor, num cartão.
        <section
          aria-label="Filtros"
          className={cn('flex flex-col gap-3', bare ? 'rounded-2xl border border-slate-200 p-5' : 'border-t border-slate-200 pt-7')}
        >
          {!bare && questions.length > 0 && <h2 className="text-lg font-semibold text-slate-950">Filtros</h2>}
          <LookupContext value={lookup ?? null}>
            <QuestionsForm
              questions={questions}
              drafts={drafts}
              errors={fieldErrors}
              running={run.isPending}
              onChange={(key, value) => setDrafts((current) => ({ ...current, [key]: value }))}
              onRun={submit}
            />
          </LookupContext>
        </section>
      )}

      {error && (
        <Alert variant={error.variant}>
          {error.message}
          {error.issues.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {error.issues.map((issue, index) => (
                <li key={index}>{issue}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}

      {run.isPending && <LoadingOverlay progress={progress} visible={slow} onCancel={cancel} />}

      {run.isPending && !result && (
        <div role="status" className="flex items-center gap-2 py-6 text-sm text-slate-500">
          <Spinner /> Gerando o relatório com os dados de agora…
        </div>
      )}

      {cancelled && !run.isPending && (
        <p role="status" className="text-sm text-slate-500">
          Geração cancelada.
        </p>
      )}

      {result && (
        <div
          aria-busy={run.isPending}
          className={cn('flex flex-col gap-3 transition-opacity', focused && 'min-h-0 flex-1', run.isPending && 'opacity-50')}
        >
          {bare ? (
            // Prévia do editor: para mudar as respostas ou buscar de novo, “Pré-visualizar” outra vez.
            <ReportView report={result} />
          ) : (
            <ReportView
              report={result}
              fit
              className={cn(focused && 'flex-1')}
              lead={
                <>
                  {back}
                  {again}
                </>
              }
              tools={actions && lastValues ? actions(lastValues) : undefined}
            />
          )}
        </div>
      )}
    </div>
  )
}
