import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Link2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { PageHeader } from '@/components/ui/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'

import { decideSuggestions, getSuggestions } from './api'
import { plural } from './labels'
import type { DecideResult, TableSuggestions } from './types'

function Check({ id, checked, onChange, children }: { id: string; checked: boolean; onChange: (id: string) => void; children: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 py-1 text-sm">
      <input type="checkbox" checked={checked} onChange={() => onChange(id)} className="mt-0.5 size-4 shrink-0 accent-brand-700" />
      <span className="min-w-0">{children}</span>
    </label>
  )
}

function TableCard({ item, unchecked, toggle }: { item: TableSuggestions; unchecked: Set<string>; toggle: (id: string) => void }) {
  return (
    <Card className="flex flex-col gap-2 p-4">
      <h2 className="font-mono text-sm text-slate-500">
        {item.schema_name}.{item.table_name}
      </h2>
      {item.table && (
        <Check id={item.table.id} checked={!unchecked.has(item.table.id)} onChange={toggle}>
          <span className="font-medium text-ink">Nome da tabela: {item.table.label}</span>
          {item.table.description && <span className="block text-slate-600">{item.table.description}</span>}
        </Check>
      )}
      {item.columns.length > 0 && (
        <div>
          <p className="text-xs font-semibold tracking-wider text-slate-500 uppercase">Campos</p>
          {item.columns.map((column) => (
            <Check key={column.id} id={column.id} checked={!unchecked.has(column.id)} onChange={toggle}>
              <span className="font-mono text-slate-500">{column.column}</span>{' '}
              <ArrowRight aria-hidden className="inline size-3 text-slate-400" />{' '}
              <span className="text-ink">{column.label}</span>
              {column.description && <span className="block text-slate-600">{column.description}</span>}
            </Check>
          ))}
        </div>
      )}
      {item.links.length > 0 && (
        <div>
          <p className="text-xs font-semibold tracking-wider text-slate-500 uppercase">Ligações novas</p>
          {item.links.map((link) => (
            <Check key={link.id} id={link.id} checked={!unchecked.has(link.id)} onChange={toggle}>
              <Link2 aria-hidden className="inline size-3.5 text-slate-500" />{' '}
              <span className="font-medium text-ink">“{link.name}”</span>: liga a{' '}
              <span className="text-ink">{link.to_table}</span>{' '}
              <span className="text-slate-500">({link.pairs.join(', ')})</span>
            </Check>
          ))}
        </div>
      )}
    </Card>
  )
}

/** As sugestões de um estudo: tudo vem marcado; o que ficar desmarcado é descartado. */
export function StudyReviewPage() {
  const { id = '', studyId = '' } = useParams()
  const queryClient = useQueryClient()
  const key = ['catalog', id, 'study', 'suggestions', studyId] as const
  const suggestions = useQuery({ queryKey: key, queryFn: () => getSuggestions(id, studyId) })
  const [unchecked, setUnchecked] = useState<Set<string>>(new Set())
  const [result, setResult] = useState<DecideResult | null>(null)
  const items = suggestions.data ?? []
  const all = items.flatMap((item) => [
    ...(item.table ? [item.table.id] : []),
    ...item.columns.map((c) => c.id),
    ...item.links.map((l) => l.id),
  ])
  const decide = useMutation({
    mutationFn: () =>
      decideSuggestions(id, studyId, {
        accept: all.filter((s) => !unchecked.has(s)),
        reject: all.filter((s) => unchecked.has(s)),
      }),
    onSuccess: async (done) => {
      setResult(done)
      setUnchecked(new Set())
      await queryClient.invalidateQueries({ queryKey: ['catalog', id] })
    },
  })
  const toggle = (item: string) =>
    setUnchecked((current) => {
      const next = new Set(current)
      if (next.has(item)) next.delete(item)
      else next.add(item)
      return next
    })
  const chosen = all.length - all.filter((s) => unchecked.has(s)).length

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title="Sugestões da IA"
        subtitle="Feitas só a partir da estrutura do banco. Confira: o que ficar marcado entra no catálogo; o resto é descartado. Depois, tudo pode ser ajustado na tela de cada tabela."
      />

      {result && (
        <Alert variant={result.skipped.length ? 'warning' : 'success'}>
          {plural(result.accepted, 'sugestão aprovada', 'sugestões aprovadas')} e{' '}
          {plural(result.rejected, 'descartada', 'descartadas')}.
          {result.skipped.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {result.skipped.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}

      {suggestions.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Carregando…
        </div>
      ) : suggestions.isError ? (
        <Alert variant="error">{authErrorMessage(suggestions.error)}</Alert>
      ) : items.length === 0 ? (
        <Card className="px-6 py-10 text-center text-sm text-slate-600">Nada para revisar.</Card>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex gap-1">
              <Button variant="ghost" size="sm" onClick={() => setUnchecked(new Set())}>
                Marcar tudo
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setUnchecked(new Set(all))}>
                Desmarcar tudo
              </Button>
            </div>
            <Button onClick={() => decide.mutate()} disabled={decide.isPending}>
              {decide.isPending && <Spinner />} Aprovar {plural(chosen, 'marcada', 'marcadas')} e descartar o resto
            </Button>
          </div>
          {decide.isError && <Alert variant="error">{authErrorMessage(decide.error)}</Alert>}
          {items.map((item) => (
            <TableCard key={item.table_id} item={item} unchecked={unchecked} toggle={toggle} />
          ))}
        </>
      )}
    </div>
  )
}
