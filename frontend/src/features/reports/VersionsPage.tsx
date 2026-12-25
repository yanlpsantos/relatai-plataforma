import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Play, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { PageHeader } from '@/components/ui/page'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { ApiError } from '@/lib/api'
import { formatDateTime, timeAgo } from '@/lib/time'
import { cn } from '@/lib/utils'

import { restoreVersion } from './api'
import { formatCode } from './code'
import { reportKeys, useComparison, useReport, useVersions } from './hooks'
import type { ReportDetail, VersionInfo } from './types'

const SOURCES: Record<VersionInfo['source'], string | null> = {
  user: null,
  restore: null, // mostra “Restaurou a versão N”
  duplicate: 'Começou como cópia de outro relatório.',
  copilot: 'Feita com o Copilot.',
}

const shown = (value: unknown) => {
  if (value === null || value === undefined) return '—'
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  return text.length > 80 ? `${text.slice(0, 80)}…` : text
}

/** O que mudou entre duas versões, em frases; os caminhos técnicos ficam recolhidos. */
function Changes({ id, from, to }: { id: string; from: number; to: number }) {
  const comparison = useComparison(id, from, to)
  if (comparison.isPending) {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Comparando…
      </p>
    )
  }
  if (comparison.isError) return <Alert variant="error">{authErrorMessage(comparison.error)}</Alert>
  const { summary, technical } = comparison.data
  if (summary.length === 0 && technical.length === 0) return <p className="text-sm text-slate-600">Nenhuma diferença.</p>
  return (
    <div className="flex flex-col gap-2 text-sm">
      <ul className="list-disc pl-5 text-slate-700">
        {summary.map((change, index) => (
          <li key={index}>{change.message}</li>
        ))}
      </ul>
      {technical.length > 0 && (
        <details className="text-xs text-slate-500">
          <summary className="cursor-pointer select-none hover:text-slate-700">Detalhes técnicos ({technical.length})</summary>
          <ul className="mt-1 flex flex-col gap-0.5 font-mono">
            {technical.map((item) => (
              <li key={item.path} className="break-all">
                {item.path}: {shown(item.before)} → {shown(item.after)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function RestoreAction({ report, version, onDone }: { report: ReportDetail; version: number; onDone: (message: string) => void }) {
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const [note, setNote] = useState('')
  const restore = useMutation({
    mutationFn: () => restoreVersion(report.id, { version, base_version: report.current_version, note: note.trim() || null }),
    onSuccess: (saved) => {
      queryClient.setQueryData(reportKeys.detail(report.id), saved)
      void queryClient.invalidateQueries({ queryKey: reportKeys.all })
      setConfirming(false)
      onDone(`A versão ${version} voltou a valer: ela virou a versão ${saved.current_version}. Nada foi apagado.`)
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'version_conflict') void queryClient.invalidateQueries({ queryKey: reportKeys.all })
    },
  })

  if (!confirming) {
    return (
      <Button variant="ghost" size="sm" onClick={() => setConfirming(true)}>
        <RotateCcw aria-hidden className="size-3.5" /> Restaurar
      </Button>
    )
  }
  const conflict = restore.error instanceof ApiError && restore.error.code === 'version_conflict'
  return (
    <form
      className="flex w-full flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm"
      onSubmit={(event) => {
        event.preventDefault()
        restore.mutate()
      }}
    >
      <p className="text-slate-700">
        Restaurar a versão {version}? Uma versão nova ({report.current_version + 1}) é criada igual a ela. As outras continuam
        guardadas.
      </p>
      <Input
        value={note}
        onChange={(e) => setNote(e.target.value)}
        maxLength={500}
        placeholder="Por que está restaurando? (opcional)"
        aria-label="Observação (opcional)"
      />
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={restore.isPending}>
          {restore.isPending && <Spinner />} Sim, restaurar
        </Button>
        <Button type="button" variant="ghost" size="sm" onClick={() => setConfirming(false)} disabled={restore.isPending}>
          Cancelar
        </Button>
      </div>
      {restore.isError && (
        <p role="alert" className="text-xs text-red-700">
          {conflict
            ? 'Alguém salvou uma versão nova enquanto isso. A lista foi atualizada; confira antes de restaurar.'
            : authErrorMessage(restore.error)}
        </p>
      )}
    </form>
  )
}

type Open = { kind: 'changes' | 'vs-current'; version: number } | null

function VersionRow({
  report,
  version,
  open,
  onToggle,
  onRestored,
}: {
  report: ReportDetail
  version: VersionInfo
  open: Open
  onToggle: (open: Open) => void
  onRestored: (message: string) => void
}) {
  const canEdit = useCan('report:edit')
  const current = version.number === report.current_version
  const toggle = (kind: 'changes' | 'vs-current') =>
    onToggle(open?.kind === kind && open.version === version.number ? null : { kind, version: version.number })
  const showing = open?.version === version.number ? open.kind : null
  const origin = version.source === 'restore' && version.restored_from ? `Restaurou a versão ${version.restored_from}.` : SOURCES[version.source]

  return (
    <li className={cn('flex flex-col gap-2 rounded-lg border bg-white p-4', current ? 'border-brand-300' : 'border-slate-200')}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            Versão {version.number}
            {current && <span className="rounded-full bg-brand-50 px-2 py-0.5 text-[11px] font-medium text-brand-800">atual</span>}
          </h2>
          <p className="text-xs text-slate-500">
            {formatDateTime(version.created_at)} ({timeAgo(version.created_at)})
            {version.created_by && ` · ${version.created_by.name}`}
          </p>
          {version.note && <p className="mt-1 text-sm text-slate-700">“{version.note}”</p>}
          {origin && <p className="mt-1 text-xs text-slate-500">{origin}</p>}
          {version.problem_count > 0 && <p className="mt-1 text-xs text-amber-700">Precisava de ajustes quando foi salva.</p>}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {version.number > 1 && (
            <Button variant="ghost" size="sm" aria-expanded={showing === 'changes'} onClick={() => toggle('changes')}>
              O que mudou
            </Button>
          )}
          {!current && (
            <>
              <Button variant="ghost" size="sm" aria-expanded={showing === 'vs-current'} onClick={() => toggle('vs-current')}>
                Comparar com a atual
              </Button>
              <Link
                to={`/relatorios/${report.id}?versao=${version.number}`}
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm font-medium text-slate-700 hover:bg-slate-100 hover:text-ink"
              >
                <Play aria-hidden className="size-3.5" /> Rodar esta versão
              </Link>
            </>
          )}
          {!current && canEdit && <RestoreAction report={report} version={version.number} onDone={onRestored} />}
        </div>
      </div>
      {showing === 'changes' && (
        <section aria-label={`O que mudou na versão ${version.number}`} className="border-t border-slate-100 pt-2">
          <p className="mb-1 text-xs font-medium text-slate-500">Da versão {version.number - 1} para a {version.number}:</p>
          <Changes id={report.id} from={version.number - 1} to={version.number} />
        </section>
      )}
      {showing === 'vs-current' && (
        <section aria-label={`Versão ${version.number} comparada com a atual`} className="border-t border-slate-100 pt-2">
          <p className="mb-1 text-xs font-medium text-slate-500">
            O que a versão atual ({report.current_version}) tem de diferente desta:
          </p>
          <Changes id={report.id} from={version.number} to={report.current_version} />
        </section>
      )}
    </li>
  )
}

/** Histórico de versões: quem salvou, quando e o que mudou; rodar ou restaurar uma anterior. */
export function VersionsPage() {
  const { id = '' } = useParams()
  const report = useReport(id)
  const versions = useVersions(id)
  const [open, setOpen] = useState<Open>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const back = (
    <Link to={`/relatorios/${id}`} className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-ink">
      <ArrowLeft aria-hidden className="size-4" /> Voltar ao relatório
    </Link>
  )
  if (report.isPending || versions.isPending) {
    return (
      <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Carregando…
      </div>
    )
  }
  if (report.isError || versions.isError) {
    const error = report.error ?? versions.error
    return (
      <div className="flex flex-col gap-4">
        {back}
        <Alert variant="error">
          {error instanceof ApiError && error.status === 404 ? 'Este relatório não existe.' : authErrorMessage(error)}
        </Alert>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title="Histórico de versões"
        subtitle={`${formatCode(report.data.code)} ${report.data.name}. Cada “Salvar” guarda uma versão nova; nenhuma é apagada.`}
      />
      {notice && <Alert variant="success">{notice}</Alert>}
      <ol className="flex flex-col gap-3">
        {versions.data.map((version) => (
          <VersionRow
            key={version.number}
            report={report.data}
            version={version}
            open={open}
            onToggle={setOpen}
            onRestored={(message) => {
              setNotice(message)
              setOpen(null)
              // A confirmação fica no topo, junto da versão nova.
              document.querySelector('h1')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            }}
          />
        ))}
      </ol>
    </div>
  )
}
