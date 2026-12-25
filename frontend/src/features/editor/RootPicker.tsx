import { Eye, Search, Table2 } from 'lucide-react'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { useCatalog } from '@/features/catalog/hooks'
import { normalize, shownName } from '@/features/catalog/labels'
import type { TableSummary } from '@/features/catalog/types'
import { cn } from '@/lib/utils'

import type { TableRef } from './definition'
import { TableName } from './TableName'

/** Escolher (ou trocar) a tabela base: cada linha do relatório é um registro dela. */
export function RootPicker({
  sourceId,
  current,
  currentLabel,
  confirm,
  onPick,
  onClose,
}: {
  sourceId: string
  current: TableRef | null
  currentLabel: string
  /** Já há algo montado a partir da tabela atual: trocar pede confirmação. */
  confirm: boolean
  onPick: (root: TableRef, label: string) => void
  onClose: () => void
}) {
  const catalog = useCatalog(sourceId)
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState<TableSummary | null>(null)

  const choose = (table: TableSummary) => {
    if (current?.schema === table.schema_name && current.table === table.name) onClose()
    else if (confirm) setPending(table)
    else onPick({ schema: table.schema_name, table: table.name }, shownName(table))
  }

  if (pending) {
    return (
      <Dialog title={`Trocar a tabela base para “${shownName(pending)}”?`} onClose={() => setPending(null)}>
        <p className="text-sm text-slate-700">
          Colunas, cálculos, filtros, agrupamentos, totais e os valores de campos nos textos montados a partir de “
          {currentLabel}” serão removidos. Títulos, textos, perguntas e imagens ficam. Dá para desfazer com Ctrl+Z.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPending(null)}>
            Cancelar
          </Button>
          <Button onClick={() => onPick({ schema: pending.schema_name, table: pending.name }, shownName(pending))}>
            Trocar a tabela base
          </Button>
        </div>
      </Dialog>
    )
  }

  const wanted = normalize(query.trim())
  const tables = (catalog.data?.tables ?? [])
    .filter((t) => t.enabled && !t.removed)
    .filter((t) => !wanted || [shownName(t), t.name, t.description ?? ''].some((text) => normalize(text).includes(wanted)))
    .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'))

  return (
    <Dialog
      title="Tabela base"
      description="Cada linha do relatório será um registro desta tabela. Busque pelo nome dela no banco ou pela descrição."
      onClose={onClose}
    >
      <div className="relative">
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-slate-400" />
        <Input
          type="search"
          aria-label="Buscar tabela"
          placeholder="Buscar tabela"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="h-9 pl-8 text-sm"
        />
      </div>
      {catalog.isPending ? (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Carregando tabelas…
        </p>
      ) : catalog.isError ? (
        <Alert variant="error">{authErrorMessage(catalog.error)}</Alert>
      ) : tables.length === 0 ? (
        <p className="text-sm text-slate-600">
          {wanted ? 'Nenhuma tabela com esse nome.' : 'Nenhuma tabela deste banco está liberada para relatórios. Peça ao administrador.'}
        </p>
      ) : (
        <ul aria-label="Tabelas" className="-mx-1 flex max-h-80 flex-col gap-1 overflow-y-auto px-1 py-0.5">
          {tables.map((table) => {
            const selected = current?.schema === table.schema_name && current.table === table.name
            const Icon = table.kind === 'view' ? Eye : Table2
            return (
              <li key={table.id}>
                <button
                  type="button"
                  aria-current={selected || undefined}
                  onClick={() => choose(table)}
                  className={cn(
                    'flex w-full items-center gap-3 rounded-lg border px-3 py-2 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
                    selected ? 'border-brand-500 bg-brand-50' : 'border-slate-200 hover:bg-slate-50',
                  )}
                >
                  <Icon aria-hidden className={cn('size-4 shrink-0', selected ? 'text-brand-700' : 'text-slate-500')} />
                  <TableName table={table} />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </Dialog>
  )
}
