import { useQuery } from '@tanstack/react-query'
import { ChevronRight, Database, KeyRound, Link2, Search, X } from 'lucide-react'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { getTable } from '@/features/catalog/api'
import { catalogKeys, useCatalog } from '@/features/catalog/hooks'
import { LOGICAL_TYPE_LABELS, normalize, plural, shownName } from '@/features/catalog/labels'
import type { TableSummary } from '@/features/catalog/types'
import { runError } from '@/features/reports/run-error'
import { cn } from '@/lib/utils'

/** Os campos de uma tabela, com as chaves em destaque (primária e as que ligam a outra tabela). */
function Columns({ sourceId, table }: { sourceId: string; table: TableSummary }) {
  const detail = useQuery({ queryKey: catalogKeys.table(sourceId, table.id), queryFn: () => getTable(sourceId, table.id) })
  if (detail.isPending) {
    return (
      <p role="status" className="flex items-center gap-2 px-4 py-3 text-sm text-slate-500">
        <Spinner /> Carregando os campos…
      </p>
    )
  }
  if (detail.isError) return <Alert variant="error">{runError(detail.error).message}</Alert>

  // Campo → tabela para onde ele aponta (chave estrangeira).
  const links = new Map<string, string>()
  for (const reference of detail.data.references) {
    if (reference.removed || reference.broken) continue
    for (const pair of reference.pairs) links.set(pair.from_column.name, reference.to_table)
  }
  const columns = detail.data.columns.filter((column) => !column.removed)

  // O nome original vem primeiro; o amigável, ao lado e mais claro. As chaves só pela cor (a
  // legenda fica no topo da janela); a tabela ligada aparece ao passar o mouse.
  return (
    <ul aria-label={`Campos de ${table.name}`} className="border-t border-slate-100 bg-slate-50/60 py-1">
      {columns.map((column) => {
        const target = links.get(column.name)
        const key = column.primary_key ? 'Chave primária' : target ? `Liga com ${target}` : undefined
        return (
          <li
            key={column.id}
            title={key}
            aria-label={key ? `${column.name} (${key})` : column.name}
            className={cn(
              'grid grid-cols-[1.25rem_minmax(0,1fr)_8rem] items-center gap-3 py-1.5 pr-4 pl-10 text-sm',
              column.primary_key && 'bg-amber-50',
              !column.primary_key && target && 'bg-brand-50/60',
            )}
          >
            {column.primary_key ? (
              <KeyRound aria-hidden className="size-4 text-amber-600" />
            ) : target ? (
              <Link2 aria-hidden className="size-4 text-brand-700" />
            ) : (
              <span />
            )}
            <span className="min-w-0 truncate">
              <span className={cn('font-mono text-[13px] text-ink', key && 'font-semibold')}>{column.name}</span>
              {column.label && <span className="ml-2 text-xs text-slate-500">{column.label}</span>}
            </span>
            <span className="truncate text-right text-xs text-slate-500" title={column.data_type}>
              {LOGICAL_TYPE_LABELS[column.logical_type]}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

function TableRow({ sourceId, table }: { sourceId: string; table: TableSummary }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="border-t border-slate-100 first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-3 px-4 py-2.5 text-left outline-none hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:ring-inset"
      >
        <ChevronRight aria-hidden className={cn('size-4 shrink-0 text-slate-400 transition-transform', open && 'rotate-90')} />
        <span className="min-w-0 flex-1 truncate">
          <span className="font-mono text-[13px] font-medium text-ink">
            <span className="font-normal text-slate-400">{table.schema_name}.</span>
            {table.name}
          </span>
          {table.label && <span className="ml-2 text-xs text-slate-500">{table.label}</span>}
        </span>
        <span className="shrink-0 text-xs text-slate-500">{plural(table.column_count, 'campo', 'campos')}</span>
      </button>
      {open && <Columns sourceId={sourceId} table={table} />}
    </li>
  )
}

/** Todas as tabelas do banco; clicar numa abre os campos dela, com as chaves em destaque. */
function DatabaseTablesDialog({ sourceId, sourceName, onClose }: { sourceId: string; sourceName: string; onClose: () => void }) {
  const catalog = useCatalog(sourceId)
  const [query, setQuery] = useState('')
  const term = normalize(query.trim())
  // Uma lista só, em ordem pelo nome original da tabela.
  const tables = (catalog.data?.tables ?? [])
    .filter((table) => !table.removed)
    .filter((table) => !term || normalize(`${shownName(table)} ${table.schema_name}.${table.name} ${table.description ?? ''}`).includes(term))
    .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR') || a.schema_name.localeCompare(b.schema_name, 'pt-BR'))

  return (
    <Dialog title={`Tabelas de ${sourceName}`} onClose={onClose} size="wide">
      <button
        type="button"
        aria-label="Fechar tabelas"
        onClick={onClose}
        className="absolute top-4 right-4 flex size-9 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <X aria-hidden className="size-5" />
      </button>
      <div className="flex items-center gap-4 border-b border-slate-200 px-6 py-3">
        <div className="relative max-w-sm flex-1">
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" />
          <Input aria-label="Buscar tabela" placeholder="Buscar tabela" value={query} onChange={(e) => setQuery(e.target.value)} className="h-9 pl-9" />
        </div>
        <span className="ml-auto flex items-center gap-4 text-xs text-slate-500">
          <span className="flex items-center gap-1.5">
            <KeyRound aria-hidden className="size-3.5 text-amber-600" /> Chave primária
          </span>
          <span className="flex items-center gap-1.5">
            <Link2 aria-hidden className="size-3.5 text-brand-700" /> Liga com outra tabela
          </span>
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-slate-50 px-6 py-5">
        {catalog.isPending ? (
          <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner /> Carregando as tabelas…
          </p>
        ) : catalog.isError ? (
          <Alert variant="error">{runError(catalog.error).message}</Alert>
        ) : tables.length === 0 ? (
          <p className="py-10 text-center text-sm text-slate-500">{term ? `Nenhuma tabela encontrada para “${query}”.` : 'Nenhuma tabela descoberta neste banco.'}</p>
        ) : (
          <ul aria-label="Tabelas" className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            {tables.map((table) => (
              <TableRow key={table.id} sourceId={sourceId} table={table} />
            ))}
          </ul>
        )}
      </div>
    </Dialog>
  )
}

/** “Ver tabelas do banco”, logo abaixo do banco de dados nas propriedades do relatório. */
export function DatabaseTablesButton({ sourceId, sourceName }: { sourceId: string; sourceName: string }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        className="flex items-center gap-1.5 self-start rounded-md text-sm font-medium text-brand-700 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <Database aria-hidden className="size-3.5" /> Ver tabelas do banco
      </button>
      {open && <DatabaseTablesDialog sourceId={sourceId} sourceName={sourceName} onClose={() => setOpen(false)} />}
    </>
  )
}
