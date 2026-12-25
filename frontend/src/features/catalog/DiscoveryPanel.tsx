import { ScanSearch, ShieldCheck } from 'lucide-react'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'

import { useDiscover, useSchemas } from './hooks'
import { plural } from './labels'
import type { SchemaSummary } from './types'

// Mesmo limite do backend: descobertas maiores pedem um escopo menor.
const MAX_OBJECTS = 10_000

/** O banco do cliente recusou ou não respondeu: a API já manda a explicação pronta. */
function errorMessage(error: unknown): string {
  if (error instanceof ApiError && error.code === 'source_unavailable') return error.message
  return authErrorMessage(error)
}

function technicalDetail(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null
  const details = error.details as { detail?: string | null } | undefined
  return details?.detail ?? null
}

function SchemaChoice({
  schemas,
  selected,
  onToggle,
}: {
  schemas: SchemaSummary[]
  selected: Set<string>
  onToggle: (name: string) => void
}) {
  if (schemas.length === 1) {
    const [only] = schemas
    return (
      <p className="text-sm text-slate-600">
        Vamos ler a área <strong className="text-ink">{only!.name}</strong> ({plural(only!.tables, 'tabela', 'tabelas')}).
      </p>
    )
  }
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-2 text-sm font-medium text-ink">Em quais áreas (schemas) procurar?</legend>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {schemas.map((schema) => (
          <label
            key={schema.name}
            className="flex cursor-pointer items-center gap-3 rounded-lg border border-slate-200 p-3 text-sm hover:border-brand-400 has-[:checked]:border-brand-500 has-[:checked]:bg-brand-50"
          >
            <input
              type="checkbox"
              checked={selected.has(schema.name)}
              onChange={() => onToggle(schema.name)}
              className="size-4 accent-brand-700"
            />
            <span className="min-w-0 flex-1 truncate font-medium">{schema.name}</span>
            <span className="shrink-0 text-xs text-slate-500">{plural(schema.tables, 'tabela', 'tabelas')}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export function DiscoveryPanel({
  sourceId,
  previousScope,
  onCancel,
}: {
  sourceId: string
  /** Áreas da descoberta anterior: vêm marcadas de novo. */
  previousScope?: { schemas: string[]; include_views: boolean }
  onCancel?: () => void
}) {
  const schemas = useSchemas(sourceId, true)
  const run = useDiscover(sourceId)
  const [selected, setSelected] = useState<Set<string> | null>(null)
  const [includeViews, setIncludeViews] = useState(previousScope?.include_views ?? false)

  const available = schemas.data ?? []
  const previous = new Set(previousScope?.schemas ?? [])
  const defaultSelection = available.some((s) => previous.has(s.name))
    ? available.filter((s) => previous.has(s.name))
    : available
  const chosen = selected ?? new Set(defaultSelection.map((s) => s.name))
  const chosenSchemas = available.filter((s) => chosen.has(s.name))
  const hasViews = available.some((s) => s.views > 0)
  const total = chosenSchemas.reduce((sum, s) => sum + s.tables + (includeViews ? s.views : 0), 0)

  function toggle(name: string) {
    const next = new Set(chosen)
    if (next.has(name)) next.delete(name)
    else next.add(name)
    setSelected(next)
  }

  function start() {
    run.mutate({ schemas: chosenSchemas.map((s) => s.name), include_views: includeViews }, { onSuccess: onCancel })
  }

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex items-start gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-brand-50">
          <ScanSearch aria-hidden className="size-5 text-brand-700" />
        </span>
        <div>
          <h2 className="font-semibold">Descobrir tabelas</h2>
          <p className="mt-0.5 text-sm text-slate-600">
            O RelatAI lê a estrutura do banco: as tabelas, os campos de cada uma e como elas se ligam.
          </p>
        </div>
      </div>

      {schemas.isPending ? (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Procurando as áreas do banco…
        </p>
      ) : schemas.isError ? (
        <Alert variant="error">
          <p>{errorMessage(schemas.error)}</p>
          {technicalDetail(schemas.error) && (
            <details className="mt-1 text-xs">
              <summary className="cursor-pointer select-none">Detalhes técnicos (para o TI)</summary>
              <p className="mt-1 font-mono break-words">{technicalDetail(schemas.error)}</p>
            </details>
          )}
        </Alert>
      ) : available.length === 0 ? (
        <Alert variant="info">
          O usuário desta conexão não enxerga nenhuma tabela. Peça ao TI permissão de leitura (SELECT) nas tabelas que
          vão aparecer nos relatórios.
        </Alert>
      ) : (
        <>
          <SchemaChoice schemas={available} selected={chosen} onToggle={toggle} />
          {hasViews && (
            <label className="flex cursor-pointer items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={includeViews}
                onChange={(e) => setIncludeViews(e.target.checked)}
                className="mt-0.5 size-4 accent-brand-700"
              />
              <span>
                <span className="font-medium text-ink">Incluir visões (views)</span>
                <span className="block text-slate-500">Consultas prontas que o TI salvou no banco.</span>
              </span>
            </label>
          )}
          {total > MAX_OBJECTS && (
            <Alert variant="error">
              As áreas escolhidas têm {total.toLocaleString('pt-BR')} tabelas; o limite por descoberta é{' '}
              {MAX_OBJECTS.toLocaleString('pt-BR')}. Desmarque algumas.
            </Alert>
          )}
          {run.isError && <Alert variant="error">{errorMessage(run.error)}</Alert>}
          <p className="flex items-start gap-2 text-xs text-slate-500">
            <ShieldCheck aria-hidden className="mt-px size-3.5 shrink-0 text-brand-700" />
            Só a estrutura é lida (nomes de tabelas e campos). Nenhum dado dos registros sai do banco.
          </p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            {onCancel && (
              <Button variant="ghost" onClick={onCancel} disabled={run.isPending}>
                Cancelar
              </Button>
            )}
            <Button onClick={start} disabled={run.isPending || chosenSchemas.length === 0 || total > MAX_OBJECTS}>
              {run.isPending ? <Spinner /> : <ScanSearch aria-hidden className="size-4" />}
              {run.isPending ? 'Lendo a estrutura do banco…' : 'Descobrir tabelas'}
            </Button>
          </div>
        </>
      )}
    </Card>
  )
}
