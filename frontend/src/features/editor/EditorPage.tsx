import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Monitor } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router'

import { LogoWordmark } from '@/components/brand/Logo'
import { Alert } from '@/components/ui/alert'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { getReport, type SavedReport } from '@/features/reports/api'
import { reportKeys } from '@/features/reports/hooks'
import { formatCode } from '@/features/reports/code'
import type { ReportDetail } from '@/features/reports/types'
import { ApiError } from '@/lib/api'
import { useMediaQuery } from '@/lib/media'

import { type Definition, newDefinition } from './definition'
import { Editor, type EditorInitial } from './Editor'
import { DESKTOP_QUERY } from './desktop'
import { type WizardResult } from './NewReportWizard'


function Screen({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col bg-frame">
      <header className="flex h-14 items-center gap-4 border-b border-slate-200 bg-surface px-4">
        <Link to="/relatorios" className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm text-slate-600 hover:bg-slate-100 hover:text-ink">
          <ArrowLeft aria-hidden className="size-4" /> Relatórios
        </Link>
        <LogoWordmark />
      </header>
      <main className="flex flex-1 items-start justify-center px-4 py-10">{children}</main>
    </div>
  )
}

function fromWizard({ code, name, categoryId, source, output }: WizardResult): EditorInitial {
  return {
    reportId: null,
    baseVersion: null,
    meta: { code: formatCode(code), name, description: '', category_id: categoryId },
    definition: newDefinition({ sourceId: source.id, title: name, output }),
    sourceName: source.name,
    issues: [],
  }
}

function fromDetail(detail: ReportDetail): EditorInitial {
  return {
    reportId: detail.id,
    baseVersion: detail.current_version,
    meta: { code: formatCode(detail.code), name: detail.name, description: detail.description ?? '', category_id: detail.category?.id ?? null },
    definition: detail.definition as unknown as Definition,
    sourceName: detail.data_sources.map((s) => s.name).join(', '),
    issues: detail.errors,
  }
}

interface Session {
  /** Chave do editor: continua a mesma quando o relatório é criado aqui (desfazer não se perde). */
  key: string
  /** Relatório criado nesta tela (a rota muda para ele sem reabrir o editor). */
  created: string | null
  initial: EditorInitial
}

export function EditorPage() {
  const { id } = useParams()
  const desktop = useMediaQuery(DESKTOP_QUERY)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  // Relatório novo: o que se preencheu em “Novo relatório” (código, nome, banco) vem pela navegação.
  const wizard = (useLocation().state as { wizard?: WizardResult } | null)?.wizard
  const [session, setSession] = useState<Session | null>(() =>
    id === undefined && wizard ? { key: 'novo', created: null, initial: fromWizard(wizard) } : null,
  )
  const [reloads, setReloads] = useState(0)

  // Sem id na rota, a sessão é a do relatório novo (inclusive no instante entre criar e a rota
  // mudar); com id, só a do relatório criado aqui.
  const current = session && (id === undefined || session.created === id) ? session : null
  const detail = useQuery({
    queryKey: reportKeys.detail(id ?? ''),
    queryFn: () => getReport(id!),
    enabled: Boolean(id) && !current,
    refetchOnWindowFocus: false,
  })

  if (!desktop) {
    return (
      <Screen>
        <div className="flex max-w-sm flex-col items-center gap-3 text-center">
          <Monitor aria-hidden className="size-10 text-brand-700" />
          <h1 className="text-lg font-semibold">Para montar relatórios, use um computador</h1>
          <p className="text-sm text-slate-600">
            O editor precisa de uma tela maior. No celular, você pode ver a lista e rodar os relatórios.
          </p>
        </div>
      </Screen>
    )
  }

  const created = (key: string, initial: EditorInitial) => (report: SavedReport) => {
    setSession({ key, created: report.id, initial })
    navigate(`/relatorios/${report.id}/editar`, { replace: true })
  }
  const reload = () => {
    if (!id) return
    queryClient.removeQueries({ queryKey: reportKeys.detail(id), exact: true })
    setSession(null)
    setReloads((n) => n + 1)
  }

  if (current) {
    return <Editor key={current.key} initial={current.initial} onCreated={created(current.key, current.initial)} onReload={reload} />
  }

  // Sem o que veio de “Novo relatório” (ex.: o endereço aberto direto), volta para as pastas.
  if (!id) return <Navigate to="/relatorios" replace />

  if (detail.isPending) {
    return (
      <Screen>
        <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Abrindo o relatório…
        </p>
      </Screen>
    )
  }
  if (detail.isError) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404
    return (
      <Screen>
        <Alert variant="error">
          {notFound ? 'Este relatório não existe.' : authErrorMessage(detail.error)}
        </Alert>
      </Screen>
    )
  }

  const key = `${id}:${reloads}`
  const initial = fromDetail(detail.data)
  return <Editor key={key} initial={initial} onCreated={created(key, initial)} onReload={reload} />
}
