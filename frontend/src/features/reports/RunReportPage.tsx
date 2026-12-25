import { ArrowLeft } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { buttonVariants } from '@/components/ui/button-variants'
import { PageHeader } from '@/components/ui/page'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { ApiError } from '@/lib/api'
import { formatDateTime } from '@/lib/time'
import { cn } from '@/lib/utils'

import { lookupSaved, runReport } from './api'
import { formatCode } from './code'
import { ExportMenu } from './ExportMenu'
import { useQuestions, useReport, useReportVersion } from './hooks'
import { ReportRunner } from './ReportRunner'

function Loading() {
  return (
    <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
      <Spinner /> Carregando…
    </div>
  )
}

export function RunReportPage() {
  const { id = '' } = useParams()
  const canEdit = useCan('report:edit')
  const canExport = useCan('report:export')
  // O código e o nome aparecem só junto com os filtros (com o relatório pronto, só ele).
  const [formShown, setFormShown] = useState(true)
  const [params] = useSearchParams()
  // `?versao=N`: uma versão anterior (vinda do histórico). Sem isso, a atual.
  const asked = Number(params.get('versao')) || null
  const report = useReport(id)
  const old = useReportVersion(id, asked)
  const questions = useQuestions(id, asked ?? undefined)

  if (report.isPending || (asked !== null && old.isPending && !old.isError) || (questions.isPending && !report.isError)) {
    return <Loading />
  }
  const back = (
    <Link to="/relatorios" className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-ink">
      <ArrowLeft aria-hidden className="size-4" /> Relatórios
    </Link>
  )
  if (report.isError || old.isError || questions.isError || !questions.data) {
    const error = report.error ?? old.error
    const notFound = error instanceof ApiError && error.status === 404
    return (
      <div className="flex flex-col gap-4">
        {back}
        <Alert variant="error">
          {notFound
            ? asked !== null && !report.isError
              ? `A versão ${asked} não existe.`
              : 'Este relatório não existe.'
            : authErrorMessage(error ?? questions.error)}
        </Alert>
      </div>
    )
  }

  const current = report.data
  const older = asked !== null && asked !== current.current_version ? old.data : undefined
  const detail = older ?? current
  const title = (
    <>
      <span className="font-mono text-slate-500">{formatCode(detail.code)}</span> {detail.name}
    </>
  )
  return (
    // Com o relatório pronto, a tela tem a altura da janela menos o topo: as margens do
    // `AppShell` encolhem para 1rem (a barra sobe e a folha cresce) e a página não rola.
    <div
      className={cn(
        'flex flex-col',
        formShown ? 'gap-8' : '-my-2 h-[calc(100svh-5rem)] min-h-96 gap-3 sm:-my-6 lg:-my-10',
      )}
    >
      {/* Com os filtros: o código e o nome; com o relatório pronto, só ele (o título
          fica para leitores de tela). */}
      {formShown ? <PageHeader title={title} /> : <h1 className="sr-only">{title}</h1>}


      {older && (
        <Alert variant="info">
          Você está vendo a <strong className="font-semibold">versão {older.version.number}</strong>, de{' '}
          {formatDateTime(older.version.created_at)}
          {older.version.created_by ? ` (${older.version.created_by.name})` : ''}. A atual é a {current.current_version}.{' '}
          <Link to={`/relatorios/${current.id}`} className="font-medium underline">
            Ver a atual
          </Link>
          {' · '}
          <Link to={`/relatorios/${current.id}/versoes`} className="font-medium underline">
            Voltar ao histórico
          </Link>
        </Alert>
      )}

      {detail.errors.length > 0 ? (
        <Alert variant="warning">
          <p className="font-medium">Este relatório precisa de ajustes antes de rodar.</p>
          <ul className="mt-1 list-disc pl-5">
            {detail.errors.map((issue) => (
              <li key={issue.path}>{issue.message}</li>
            ))}
          </ul>
          <p className="mt-1">
            {older ? (
              'Esta versão não roda com o catálogo de agora.'
            ) : canEdit ? (
              <Link to={`/relatorios/${current.id}/editar`} className="font-medium underline">
                Abrir no editor para corrigir
              </Link>
            ) : (
              'Peça a quem edita os relatórios.'
            )}
          </p>
        </Alert>
      ) : (
        <ReportRunner
          key={older?.version.number ?? 'atual'}
          questions={questions.data}
          onFormShown={setFormShown}
          back={
            <Link
              to={current.category ? `/relatorios?categoria=${current.category.id}` : '/relatorios'}
              className={buttonVariants({ variant: 'ghost', size: 'sm' })}
            >
              <ArrowLeft aria-hidden className="size-4" /> Voltar aos relatórios
            </Link>
          }
          run={(input, onProgress, signal) => runReport(current.id, { ...input, version: older?.version.number }, onProgress, signal)}
          lookup={(key, search, offset) => lookupSaved(current.id, key, search, offset, older?.version.number)}
          actions={
            canExport
              ? (values) => (
                  <ExportMenu
                    reportId={current.id}
                    input={{ values, version: older?.version.number }}
                    excelOnly={(detail.definition as { page?: { output?: string } }).page?.output === 'excel'}
                  />
                )
              : undefined
          }
        />
      )}
    </div>
  )
}
