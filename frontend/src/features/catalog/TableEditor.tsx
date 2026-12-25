import { KeyRound } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'
import { UNSAVED_CHANGES_MESSAGE, useUnsavedChangesWarning } from '@/lib/unsaved-changes'
import { cn } from '@/lib/utils'

import { useUpdateTable } from './hooks'
import { LOGICAL_TYPE_LABELS } from './labels'
import type { Curated, CuratedUpdate, TableDetail, TableUpdate } from './types'

// Mesmos limites do backend.
const LABEL_MAX = 120
const DESCRIPTION_MAX = 500

interface Draft {
  label: string
  description: string
  enabled: boolean
}

function draftOf(item: Curated): Draft {
  return { label: item.label ?? '', description: item.description ?? '', enabled: item.enabled }
}

/** Só o que mudou; texto vazio vira null (volta ao nome técnico / sem descrição). */
function changesOf(item: Curated, draft: Draft): CuratedUpdate {
  const clean = (text: string) => text.trim().replace(/\s+/g, ' ') || null
  const changes: CuratedUpdate = {}
  if (clean(draft.label) !== item.label) changes.label = clean(draft.label)
  if (clean(draft.description) !== item.description) changes.description = clean(draft.description)
  if (draft.enabled !== item.enabled) changes.enabled = draft.enabled
  return changes
}

function payloadOf(table: TableDetail, draft: Draft, columns: Record<string, Draft>): TableUpdate | null {
  const body: TableUpdate = changesOf(table, draft)
  const changedColumns = table.columns
    .map((column) => ({ id: column.id, ...changesOf(column, columns[column.id]!) }))
    .filter((change) => Object.keys(change).length > 1)
  if (changedColumns.length > 0) body.columns = changedColumns
  return Object.keys(body).length > 0 ? body : null
}

export function TableEditor({ sourceId, table, onDone }: { sourceId: string; table: TableDetail; onDone: (saved: boolean) => void }) {
  const update = useUpdateTable(sourceId, table.id)
  const editable = table.columns.filter((column) => !column.removed)
  const [draft, setDraft] = useState(() => draftOf(table))
  const [columns, setColumns] = useState(() => Object.fromEntries(table.columns.map((c) => [c.id, draftOf(c)])))
  const [invalid, setInvalid] = useState<Set<string>>(new Set())
  const [error, setError] = useState<string | null>(null)

  const formRef = useRef<HTMLDivElement>(null)
  // Nome recusado: leva a pessoa até o primeiro campo com problema (pode estar fora da tela).
  useEffect(() => {
    if (invalid.size === 0) return
    formRef.current?.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus()
  }, [invalid])

  const payload = payloadOf(table, draft, columns)
  useUnsavedChangesWarning(payload !== null && !update.isSuccess)

  function setColumn(id: string, change: Partial<Draft>) {
    setColumns((current) => ({ ...current, [id]: { ...current[id]!, ...change } }))
    setInvalid(new Set())
  }

  function cancel() {
    if (payload && !window.confirm(UNSAVED_CHANGES_MESSAGE)) return
    onDone(false)
  }

  function save() {
    if (!payload) return
    setError(null)
    update.mutate(payload, {
      onSuccess: () => onDone(true),
      onError: (err) => {
        if (err instanceof ApiError && err.code === 'duplicate_label') {
          const details = err.details as { ids?: string[] } | undefined
          setInvalid(new Set(details?.ids ?? []))
          setError(err.message)
        } else if (err instanceof ApiError && err.code === 'validation_error') {
          setError('Algum nome ou descrição está longo demais.')
        } else {
          setError(authErrorMessage(err))
        }
      },
    })
  }

  return (
    <div ref={formRef} className="flex flex-col gap-6">
      <Card className="flex flex-col gap-4 p-5">
        <h2 className="font-semibold">Sobre a tabela</h2>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <FormField
            label="Nome amigável"
            hint={`Em branco, aparece o nome técnico (${table.name}).`}
            error={invalid.has(table.id) ? 'Escolha outro nome.' : null}
          >
            <Input
              value={draft.label}
              maxLength={LABEL_MAX}
              placeholder={table.name}
              onChange={(e) => {
                setDraft({ ...draft, label: e.target.value })
                setInvalid(new Set())
              }}
            />
          </FormField>
          <FormField label="Descrição" hint="O que tem nesta tabela, em poucas palavras.">
            <Input
              value={draft.description}
              maxLength={DESCRIPTION_MAX}
              onChange={(e) => setDraft({ ...draft, description: e.target.value })}
            />
          </FormField>
        </div>
        <div className="flex items-start gap-3">
          <Switch
            checked={draft.enabled}
            onChange={(enabled) => setDraft({ ...draft, enabled })}
            aria-labelledby="table-enabled-label"
          />
          <p className="text-sm">
            <span id="table-enabled-label" className="font-medium text-ink">
              Usar nos relatórios
            </span>
            <span className="block text-slate-500">Desligada, a tabela não aparece para quem monta relatórios.</span>
          </p>
        </div>
      </Card>

      <Card className="overflow-hidden">
        <div className="border-b border-slate-100 px-4 py-3">
          <h2 className="font-semibold">Campos</h2>
          <p className="mt-0.5 text-sm text-slate-500">
            Dê nomes que as pessoas entendam. Desligue os campos que não devem aparecer nos relatórios.
          </p>
        </div>
        <div className="hidden grid-cols-[minmax(0,11rem)_minmax(0,1fr)_minmax(0,1fr)_3.5rem] gap-3 bg-slate-50 px-4 py-2 text-xs font-medium text-slate-500 md:grid">
          <span>Campo no banco</span>
          <span>Nome amigável</span>
          <span>Descrição</span>
          <span>Usar</span>
        </div>
        <ul className="divide-y divide-slate-100">
          {editable.map((column) => {
            const value = columns[column.id]!
            return (
              <li
                key={column.id}
                className={cn(
                  'grid grid-cols-[minmax(0,1fr)_auto] gap-2 px-4 py-3 md:grid-cols-[minmax(0,11rem)_minmax(0,1fr)_minmax(0,1fr)_3.5rem] md:items-center md:gap-3',
                  !value.enabled && 'bg-slate-50',
                )}
              >
                <div className="min-w-0">
                  <span className="flex items-center gap-1.5 font-mono text-sm break-all text-ink">
                    {column.name}
                    {column.primary_key && <KeyRound aria-label="Chave" className="size-3.5 shrink-0 text-brand-700" />}
                  </span>
                  <span className="block text-xs text-slate-500">{LOGICAL_TYPE_LABELS[column.logical_type]}</span>
                </div>
                <Input
                  className="col-span-2 md:col-span-1 md:col-start-2 md:row-start-1"
                  value={value.label}
                  maxLength={LABEL_MAX}
                  placeholder={column.name}
                  aria-label={`Nome amigável de ${column.name}`}
                  aria-invalid={invalid.has(column.id) || undefined}
                  onChange={(e) => setColumn(column.id, { label: e.target.value })}
                />
                <Input
                  className="col-span-2 md:col-span-1 md:col-start-3 md:row-start-1"
                  value={value.description}
                  maxLength={DESCRIPTION_MAX}
                  placeholder="Descrição (opcional)"
                  aria-label={`Descrição de ${column.name}`}
                  onChange={(e) => setColumn(column.id, { description: e.target.value })}
                />
                {/* No celular fica ao lado do nome do campo; no computador, na última coluna. */}
                <Switch
                  className="col-start-2 row-start-1 md:col-start-4"
                  checked={value.enabled}
                  onChange={(enabled) => setColumn(column.id, { enabled })}
                  aria-label={`Usar ${column.name} nos relatórios`}
                />
              </li>
            )
          })}
        </ul>
      </Card>

      <div className="sticky bottom-0 -mx-4 flex flex-col gap-3 border-t border-slate-200 bg-white/95 px-4 py-3 backdrop-blur sm:mx-0 sm:rounded-xl sm:border">
        {error && <Alert variant="error">{error}</Alert>}
        <div className="flex items-center justify-end gap-2">
          {!payload && <p className="mr-auto hidden text-sm text-slate-500 sm:block">Nenhuma alteração ainda.</p>}
          <Button variant="ghost" onClick={cancel} disabled={update.isPending}>
            Cancelar
          </Button>
          <Button onClick={save} disabled={!payload || update.isPending}>
            {update.isPending && <Spinner />}
            Salvar alterações
          </Button>
        </div>
      </div>
    </div>
  )
}
