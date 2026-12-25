import { Plus, X } from 'lucide-react'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

import { useCatalog, useCatalogTable, useCreateRelationship } from './hooks'
import { LOGICAL_TYPE_LABELS, normalize, shownName } from './labels'
import type { Column, LogicalType, TableDetail } from './types'

const MAX_PAIRS = 10

// Tipos que podem ser comparados entre si (mesma regra do backend).
const FAMILY: Partial<Record<LogicalType, string>> = {
  text: 'text',
  integer: 'number',
  decimal: 'number',
  date: 'date',
  datetime: 'date',
  time: 'time',
  boolean: 'boolean',
  binary: 'binary',
}

interface Pair {
  from: string
  to: string
}

function columnOption(column: Column) {
  return (
    <option key={column.id} value={column.name}>
      {column.label ? `${column.label} (${column.name})` : column.name}
    </option>
  )
}

/** Criação guiada: "esta tabela aponta para aquela, por estes campos". */
export function LinkForm({ sourceId, table, onDone }: { sourceId: string; table: TableDetail; onDone: () => void }) {
  const catalog = useCatalog(sourceId)
  const create = useCreateRelationship(sourceId)
  const [targetId, setTargetId] = useState('')
  const [pairs, setPairs] = useState<Pair[]>([{ from: '', to: '' }])
  const [touchedFirstTo, setTouchedFirstTo] = useState(false)
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const target = useCatalogTable(sourceId, targetId, Boolean(targetId))

  const targets = (catalog.data?.tables ?? [])
    .filter((t) => !t.removed)
    .sort((a, b) => shownName(a).localeCompare(shownName(b), 'pt-BR'))
  const fromColumns = table.columns.filter((c) => !c.removed)
  const toColumns = target.data?.columns.filter((c) => !c.removed) ?? []
  const targetName = target.data ? shownName(target.data) : 'a outra tabela'

  // Sugestão inicial: a chave da tabela de destino, quando ela tem uma só.
  const keys = toColumns.filter((c) => c.primary_key)
  const effective = pairs.map((pair, index) =>
    index === 0 && !touchedFirstTo && !pair.to && keys.length === 1 ? { ...pair, to: keys[0]!.name } : pair,
  )

  const byName = (columns: Column[], columnName: string) => columns.find((c) => c.name === columnName)
  const mismatches = effective.flatMap((pair) => {
    const a = byName(fromColumns, pair.from)
    const b = byName(toColumns, pair.to)
    const fa = a && FAMILY[a.logical_type]
    const fb = b && FAMILY[b.logical_type]
    return a && b && fa && fb && fa !== fb ? [{ a, b }] : []
  })
  const firstFrom = effective.length === 1 ? byName(fromColumns, effective[0]!.from) : undefined
  const baseName = firstFrom?.label ?? (target.data ? targetName : '')
  // Mesma regra do backend: nome automático repetido ganha os campos entre parênteses; repetido
  // com um nome dado por alguém, é recusado.
  const same = table.references.find((r) => !r.removed && normalize(r.name) === normalize(baseName))
  const autoName =
    same && !same.custom_name && effective.every((p) => p.from)
      ? `${baseName} (${effective.map((p) => p.from).join(', ')})`
      : baseName
  const nameTaken = Boolean(same?.custom_name) && !name.trim()
  const filled = Boolean(target.data) && effective.every((p) => p.from && p.to)
  const complete = filled && !nameTaken

  function setPair(index: number, change: Partial<Pair>) {
    if (index === 0 && change.to !== undefined) setTouchedFirstTo(true)
    setPairs(effective.map((pair, i) => (i === index ? { ...pair, ...change } : pair)))
    setError(null)
  }

  function submit() {
    if (!complete) return
    setError(null)
    create.mutate(
      {
        from_table_id: table.id,
        to_table_id: targetId,
        pairs: effective.map((p) => ({ from_column: p.from, to_column: p.to })),
        name: name.trim() || null,
      },
      {
        onSuccess: onDone,
        onError: (err) =>
          setError(
            err instanceof ApiError && ['duplicate_label', 'duplicate_relationship', 'invalid_relationship'].includes(err.code)
              ? err.message
              : authErrorMessage(err),
          ),
      },
    )
  }

  return (
    <div className="flex flex-col gap-4 rounded-lg border border-brand-100 bg-brand-50/40 p-4">
      <h3 className="font-medium text-ink">Nova ligação</h3>

      <FormField label={`${shownName(table)} aponta para`}>
        <Select
          value={targetId}
          onChange={(e) => {
            setTargetId(e.target.value)
            setPairs([{ from: '', to: '' }])
            setTouchedFirstTo(false)
            setError(null)
          }}
        >
          <option value="">Escolha a tabela…</option>
          {targets.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label ? `${t.label} (${t.name})` : t.name}
            </option>
          ))}
        </Select>
      </FormField>

      {targetId && target.isPending && (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Carregando os campos…
        </p>
      )}

      {target.data && (
        <>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium text-ink">Por quais campos?</legend>
            {effective.map((pair, index) => (
              <div
                key={index}
                className={cn(
                  'grid grid-cols-[minmax(0,1fr)_auto] items-end gap-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)_auto]',
                  // No celular os pares ficam empilhados: uma linha separa um do outro.
                  index > 0 && 'border-t border-brand-100 pt-3 sm:border-0 sm:pt-0',
                )}
              >
                <div className="flex flex-col gap-1">
                  <Label htmlFor={`link-from-${index}`} className="text-xs text-slate-500">
                    Campo em {shownName(table)}
                  </Label>
                  <Select id={`link-from-${index}`} value={pair.from} onChange={(e) => setPair(index, { from: e.target.value })}>
                    <option value="">Escolha…</option>
                    {fromColumns.map(columnOption)}
                  </Select>
                </div>
                <span aria-hidden className="hidden h-10 items-center text-slate-400 sm:flex">
                  =
                </span>
                <div className="col-start-1 flex flex-col gap-1 sm:col-start-3">
                  <Label htmlFor={`link-to-${index}`} className="text-xs text-slate-500">
                    Campo em {targetName}
                  </Label>
                  <Select id={`link-to-${index}`} value={pair.to} onChange={(e) => setPair(index, { to: e.target.value })}>
                    <option value="">Escolha…</option>
                    {toColumns.map(columnOption)}
                  </Select>
                </div>
                {effective.length > 1 ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="col-start-2 row-start-1 h-10 sm:col-start-4"
                    aria-label={`Tirar o par ${index + 1}`}
                    onClick={() => setPairs(effective.filter((_, i) => i !== index))}
                  >
                    <X aria-hidden className="size-4" />
                  </Button>
                ) : (
                  <span className="hidden sm:block sm:w-8" />
                )}
              </div>
            ))}
            {effective.length < MAX_PAIRS && (
              <div>
                <Button variant="ghost" size="sm" onClick={() => setPairs([...effective, { from: '', to: '' }])}>
                  <Plus aria-hidden className="size-4" /> Usar mais um campo
                </Button>
                <p className="px-3 text-xs text-slate-500">Para ligações por mais de um campo, como empresa + matrícula.</p>
              </div>
            )}
          </fieldset>

          <FormField
            label="Nome da ligação (opcional)"
            hint={autoName ? `Em branco, fica “${autoName}”.` : 'Ex.: “Gestor imediato”.'}
            error={nameTaken ? `Já existe uma ligação chamada “${baseName}”. Dê outro nome.` : null}
          >
            <Input value={name} maxLength={120} placeholder={autoName} onChange={(e) => setName(e.target.value)} />
          </FormField>

          {filled && (
            <p className="text-sm text-slate-700">
              Para cada registro de <strong>{shownName(table)}</strong>, o RelatAI vai buscar o registro de{' '}
              <strong>{targetName}</strong> em que{' '}
              {effective.map((p, i) => (
                <span key={i}>
                  {i > 0 && ' e '}
                  <code className="text-xs">{p.from}</code> = <code className="text-xs">{p.to}</code>
                </span>
              ))}
              .
            </p>
          )}

          {mismatches.map(({ a, b }) => (
            <Alert key={`${a.name}-${b.name}`} variant="warning">
              {a.name} é {LOGICAL_TYPE_LABELS[a.logical_type]} e {b.name} é {LOGICAL_TYPE_LABELS[b.logical_type]}.
              Ligações entre tipos diferentes costumam não encontrar nada. Confira antes de criar.
            </Alert>
          ))}
        </>
      )}

      {error && <Alert variant="error">{error}</Alert>}

      <div className="flex items-center justify-end gap-2">
        <Button variant="ghost" onClick={onDone} disabled={create.isPending}>
          Cancelar
        </Button>
        <Button onClick={submit} disabled={!complete || create.isPending}>
          {create.isPending && <Spinner />}
          Criar ligação
        </Button>
      </div>
    </div>
  )
}
