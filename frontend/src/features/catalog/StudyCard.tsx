import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { AiMark } from '@/features/copilot/AiMark'

import { getStudyState, startStudy } from './api'
import { plural } from './labels'
import type { Study } from './types'

// Lotes do estudo no servidor: até 12 tabelas por pedido à IA.
const TABLES_PER_CALL = 12

const studyKey = (sourceId: string, prefix = '') => ['catalog', sourceId, 'study', prefix] as const

function running(study: Study | null | undefined) {
  return study?.status === 'queued' || study?.status === 'running'
}

function StartDialog({ sourceId, onClose }: { sourceId: string; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [prefix, setPrefix] = useState('')
  const wanted = prefix.trim()
  const state = useQuery({ queryKey: studyKey(sourceId, wanted), queryFn: () => getStudyState(sourceId, wanted) })
  const start = useMutation({
    mutationFn: () => startStudy(sourceId, wanted),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['catalog', sourceId, 'study'] })
      onClose()
    },
  })
  const count = state.data?.candidates ?? 0
  const tooMany = state.data ? count > state.data.max_tables : false
  return (
    <Dialog
      title="Estudar o banco com a IA"
      description="A IA lê só a estrutura das tabelas sem nome amigável — nomes técnicos, tipos e chaves —, nunca os dados. Ela sugere nomes, descrições e ligações; nada muda no catálogo até você aprovar."
      onClose={start.isPending ? undefined : onClose}
    >
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-ink">Só as tabelas cujo nome começa com (opcional)</span>
        <Input value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="ex.: ben_" maxLength={64} />
        <span className="text-xs text-slate-500">
          Vazio: todas as que ainda não têm nome.
        </span>
      </label>
      <p role="status" className="text-sm text-slate-700">
        {state.isPending ? (
          <Spinner />
        ) : tooMany ? (
          `São ${count} tabelas; o estudo lê até ${state.data?.max_tables} de uma vez. Informe o começo do nome para estudar uma parte.`
        ) : count === 0 ? (
          'Nenhuma tabela sem nome com esse começo.'
        ) : (
          `${plural(count, 'tabela será estudada', 'tabelas serão estudadas')} (cerca de ${plural(
            Math.ceil(count / TABLES_PER_CALL),
            'pedido',
            'pedidos',
          )} à IA). O robô faz isso em segundo plano.`
        )}
      </p>
      {start.isError && <Alert variant="error">{authErrorMessage(start.error)}</Alert>}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose} disabled={start.isPending}>
          Voltar
        </Button>
        <Button onClick={() => start.mutate()} disabled={count === 0 || tooMany || start.isPending}>
          {start.isPending && <Spinner />} Estudar
        </Button>
      </div>
    </Dialog>
  )
}

/** Tabelas sem nome amigável (comum em ERPs): a IA sugere, alguém aprova. */
export function StudyCard({ sourceId }: { sourceId: string }) {
  const state = useQuery({
    queryKey: studyKey(sourceId),
    queryFn: () => getStudyState(sourceId),
    refetchInterval: (query) => (running(query.state.data?.study) ? 3000 : false),
  })
  const [open, setOpen] = useState(false)
  const data = state.data
  if (!data?.ai_available) return null
  const study = data.study
  if (data.candidates === 0 && !study?.pending_count && !running(study)) return null
  const busy = running(study)
  return (
    <Card className="flex flex-col gap-3 p-4">
      <div className="flex items-start gap-3">
        <AiMark className="mt-0.5 size-5" />
        <div className="min-w-0 flex-1">
          <h2 className="font-medium text-ink">Estudar o banco com a IA</h2>
          <p className="text-sm text-slate-600">
            {data.candidates > 0
              ? `${plural(data.candidates, 'tabela ainda não tem', 'tabelas ainda não têm')} nome amigável. `
              : ''}
            A IA lê só a estrutura (nunca os dados) e sugere nomes, descrições e ligações; você aprova o que quiser.
          </p>
        </div>
        {!busy && data.candidates > 0 && (
          <Button variant="secondary" onClick={() => setOpen(true)} className="shrink-0">
            Estudar
          </Button>
        )}
      </div>
      {study && busy && (
        <div role="status" className="flex flex-col gap-1 text-sm text-slate-700">
          <span className="flex items-center gap-2">
            <AiMark thinking className="size-4" /> Estudando: {study.done_count} de {study.table_count} tabelas…
          </span>
          <span className="h-1.5 overflow-hidden rounded-full bg-slate-100">
            <span
              className="block h-full bg-brand-600 transition-all"
              style={{ width: `${Math.round((study.done_count / Math.max(study.table_count, 1)) * 100)}%` }}
            />
          </span>
        </div>
      )}
      {study?.status === 'failed' && <Alert variant="error">O último estudo parou: {study.error}</Alert>}
      {study && !busy && study.pending_count > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-brand-50 px-3 py-2 text-sm text-ink">
          <span>{plural(study.pending_count, 'sugestão espera', 'sugestões esperam')} a sua revisão.</span>
          <Link to={`/fontes/${sourceId}/sugestoes/${study.id}`} className="font-medium text-brand-700 hover:underline">
            Revisar sugestões
          </Link>
        </div>
      )}
      {study?.status === 'done' && study.pending_count === 0 && study.suggestion_count === 0 && (
        <p className="text-sm text-slate-600">O último estudo terminou sem sugestões.</p>
      )}
      {open && <StartDialog sourceId={sourceId} onClose={() => setOpen(false)} />}
    </Card>
  )
}
