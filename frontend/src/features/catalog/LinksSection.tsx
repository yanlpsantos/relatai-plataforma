import { ArrowRight, Link2, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

import { useDeleteRelationship, useUpdateRelationship } from './hooks'
import { LinkForm } from './LinkForm'
import type { Relationship, TableDetail } from './types'

const ORIGIN: Record<Relationship['origin'], string> = {
  declared: 'Do banco',
  manual: 'Criada no RelatAI',
  ai: 'Sugerida pela IA',
}

function Badge({ tone = 'slate', children }: { tone?: 'slate' | 'amber'; children: ReactNode }) {
  return (
    <span
      className={cn(
        'rounded-full px-2 py-0.5 text-[11px] font-medium',
        tone === 'amber' ? 'bg-amber-50 text-amber-800' : 'bg-slate-100 text-slate-600',
      )}
    >
      {children}
    </span>
  )
}

function fields(columns: string[]) {
  return <code className="text-xs text-slate-600">{columns.join(', ')}</code>
}

function RenameForm({ sourceId, rel, onDone }: { sourceId: string; rel: Relationship; onDone: () => void }) {
  const update = useUpdateRelationship(sourceId, rel.id)
  const [name, setName] = useState(rel.custom_name ?? '')
  const [error, setError] = useState<string | null>(null)
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        update.mutate(
          { name: name.trim() || null },
          {
            onSuccess: onDone,
            onError: (err) =>
              setError(err instanceof ApiError && err.code === 'duplicate_label' ? err.message : authErrorMessage(err)),
          },
        )
      }}
    >
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input
          autoFocus
          value={name}
          maxLength={120}
          placeholder="Em branco, usa o nome automático"
          aria-label={`Novo nome da ligação “${rel.name}”`}
          aria-invalid={error ? true : undefined}
          onChange={(e) => {
            setName(e.target.value)
            setError(null)
          }}
        />
        <div className="flex gap-2">
          <Button type="submit" size="sm" className="h-10" disabled={update.isPending}>
            Salvar
          </Button>
          <Button variant="ghost" size="sm" className="h-10" onClick={onDone}>
            Cancelar
          </Button>
        </div>
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-700">
          {error}
        </p>
      )}
    </form>
  )
}

function LinkRow({
  sourceId,
  rel,
  outgoing,
  canManage,
}: {
  sourceId: string
  rel: Relationship
  /** Ligação que sai desta tabela (as que chegam são ajustadas na tabela de origem). */
  outgoing: boolean
  canManage: boolean
}) {
  const update = useUpdateRelationship(sourceId, rel.id)
  const remove = useDeleteRelationship(sourceId, rel.id)
  const [renaming, setRenaming] = useState(false)
  const actions = canManage && outgoing && !rel.removed
  const fromColumns = rel.pairs.map((p) => p.from_column.name)
  const toColumns = rel.pairs.map((p) => p.to_column.name)
  const other = outgoing
    ? { id: rel.to_table_id, name: rel.to_table }
    : { id: rel.from_table_id, name: rel.from_table }

  return (
    <li className={cn('flex flex-col gap-2 py-3', (!rel.enabled || rel.removed) && 'opacity-70')}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-medium text-ink">{rel.name}</span>
            <Badge>{ORIGIN[rel.origin]}</Badge>
            {!rel.enabled && <Badge>Desligada</Badge>}
            {rel.removed && <Badge tone="amber">Não existe mais no banco</Badge>}
            {rel.broken && !rel.removed && <Badge tone="amber">Quebrada</Badge>}
            {rel.type_mismatch && <Badge tone="amber">Tipos diferentes</Badge>}
          </p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            {outgoing ? (
              <>
                {fields(fromColumns)}
                <ArrowRight aria-hidden className="size-3.5 text-slate-400" />
                <Link to={`/fontes/${sourceId}/tabelas/${other.id}`} className="font-medium text-brand-700 hover:underline">
                  {other.name}
                </Link>
                <span className="text-slate-500">({fields(toColumns)})</span>
              </>
            ) : (
              <>
                <Link to={`/fontes/${sourceId}/tabelas/${other.id}`} className="font-medium text-brand-700 hover:underline">
                  {other.name}
                </Link>
                <span className="text-slate-500">({fields(fromColumns)})</span>
                <ArrowRight aria-hidden className="size-3.5 text-slate-400" />
                {fields(toColumns)}
              </>
            )}
          </p>
          {rel.broken && !rel.removed && (
            <p className="mt-1 text-xs text-amber-800">
              Algum campo desta ligação não existe mais no banco. Ela não será usada até ser recriada.
            </p>
          )}
        </div>
        {actions && (
          <Switch
            className="mt-0.5"
            checked={rel.enabled}
            disabled={update.isPending}
            onChange={(enabled) => update.mutate({ enabled })}
            aria-label={`Usar a ligação “${rel.name}” nos relatórios`}
          />
        )}
      </div>
      {actions &&
        (renaming ? (
          <RenameForm sourceId={sourceId} rel={rel} onDone={() => setRenaming(false)} />
        ) : (
          <div className="-ml-3 flex flex-wrap gap-1">
            <Button variant="ghost" size="sm" onClick={() => setRenaming(true)}>
              <Pencil aria-hidden className="size-3.5" /> Renomear
            </Button>
            {rel.origin !== 'declared' && (
              <Button
                variant="ghost"
                size="sm"
                disabled={remove.isPending}
                onClick={() => {
                  if (window.confirm(`Excluir a ligação “${rel.name}”?`)) remove.mutate()
                }}
              >
                <Trash2 aria-hidden className="size-3.5" /> Excluir
              </Button>
            )}
          </div>
        ))}
      {(update.isError || remove.isError) && (
        <p role="alert" className="text-xs text-red-700">
          {authErrorMessage(update.error ?? remove.error)}
        </p>
      )}
    </li>
  )
}

export function LinksSection({
  sourceId,
  table,
  canManage,
}: {
  sourceId: string
  table: TableDetail
  canManage: boolean
}) {
  const [creating, setCreating] = useState(false)
  const noLinks = table.references.length === 0 && table.referenced_by.length === 0

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold">
            <Link2 aria-hidden className="size-4 text-brand-700" /> Ligações com outras tabelas
          </h2>
          <p className="mt-0.5 text-sm text-slate-500">
            Dizem como juntar os dados desta tabela com os de outra, como o departamento de cada colaborador.
          </p>
        </div>
        {canManage && !creating && !table.removed && (
          <Button variant="secondary" size="sm" onClick={() => setCreating(true)}>
            <Plus aria-hidden className="size-4" /> Criar ligação
          </Button>
        )}
      </div>

      {creating && <LinkForm sourceId={sourceId} table={table} onDone={() => setCreating(false)} />}

      {noLinks && !creating && (
        <p className="text-sm text-slate-600">
          O banco não declara nenhuma ligação desta tabela com outras.
          {canManage && ' Use “Criar ligação” para dizer ao RelatAI como ela se liga às outras.'}
        </p>
      )}

      {table.references.length > 0 && (
        <div>
          <h3 className="text-sm font-medium text-slate-700">Esta tabela aponta para</h3>
          <ul className="divide-y divide-slate-100">
            {table.references.map((rel) => (
              <LinkRow key={rel.id} sourceId={sourceId} rel={rel} outgoing canManage={canManage} />
            ))}
          </ul>
        </div>
      )}
      {table.referenced_by.length > 0 && (
        <div>
          <h3 className="text-sm font-medium text-slate-700">Tabelas que apontam para esta</h3>
          <ul className="divide-y divide-slate-100">
            {table.referenced_by.map((rel) => (
              <LinkRow key={`in-${rel.id}`} sourceId={sourceId} rel={rel} outgoing={false} canManage={canManage} />
            ))}
          </ul>
        </div>
      )}
      {table.external_references.length > 0 && (
        <div className="text-sm text-slate-600">
          <h3 className="text-sm font-medium text-slate-700">Fora das áreas descobertas</h3>
          <ul className="mt-1 flex flex-col gap-1">
            {table.external_references.map((link, index) => (
              <li key={index} className="flex flex-wrap items-center gap-x-2">
                {fields(link.columns)}
                <ArrowRight aria-hidden className="size-3.5 text-slate-400" />
                <span className="font-medium text-ink" title="Tabela fora das áreas descobertas">
                  {link.other_schema}.{link.other_table}
                </span>
                <span className="text-slate-500">({fields(link.other_columns)})</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  )
}
