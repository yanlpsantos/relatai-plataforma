import { useDraggable } from '@dnd-kit/core'
import {
  Calendar,
  Check,
  ChevronRight,
  Clock,
  FolderClosed,
  FolderOpen,
  Hash,
  Plus,
  Search,
  ToggleLeft,
  Type,
  type LucideIcon,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { useCatalogTable } from '@/features/catalog/hooks'
import { normalize, shownName } from '@/features/catalog/labels'
import type { Column, LogicalType, Relationship, TableSummary } from '@/features/catalog/types'
import { cn } from '@/lib/utils'

import type { FieldToAdd, LinkStep } from './definition'
import { TableName } from './TableName'

/** Ligações abertas a partir da tabela principal: colaborador › gestor › departamento. */
export const MAX_DEPTH = 3

const USABLE: LogicalType[] = ['text', 'integer', 'decimal', 'date', 'datetime', 'time', 'boolean']

const TYPE_ICONS: Partial<Record<LogicalType, { icon: LucideIcon; label: string }>> = {
  text: { icon: Type, label: 'Texto' },
  integer: { icon: Hash, label: 'Número' },
  decimal: { icon: Hash, label: 'Número' },
  date: { icon: Calendar, label: 'Data' },
  datetime: { icon: Calendar, label: 'Data e hora' },
  time: { icon: Clock, label: 'Hora' },
  boolean: { icon: ToggleLeft, label: 'Sim/Não' },
}

export function TypeIcon({ type, className }: { type: LogicalType | null; className?: string }) {
  const entry = type ? TYPE_ICONS[type] : undefined
  const Icon = entry?.icon ?? Type
  return <Icon aria-hidden className={cn('size-3.5 shrink-0 text-slate-400', className)} />
}

export interface TreeContext {
  sourceId: string
  /** Resumo das tabelas do catálogo pelo id (para saber se a de destino está liberada). */
  tables: Map<string, TableSummary>
  isColumn: (path: LinkStep[], column: string) => boolean
  onAdd: (field: FieldToAdd, column: Column) => void
  query: string
  /** Rótulo do botão de cada campo (padrão: incluir na tabela). */
  actionLabel?: (label: string) => string
  /** Arrastar para a folha (desligado quando a árvore serve só para escolher um campo). */
  draggable?: boolean
  /** Só alguns campos (ex.: só datas, num cálculo de tempo). */
  accept?: (column: Column) => boolean
}

function FieldItem({ ctx, path, column }: { ctx: TreeContext; path: LinkStep[]; column: Column }) {
  const label = shownName(column)
  const pathLabel = path.map((step) => step.name).join(' › ')
  const field: FieldToAdd = { path, column: column.name, label, pathLabel }
  const id = `field:${path.map((s) => `${s.table.schema}.${s.table.table}(${s.via.join(',')})`).join('/')}:${column.name}`
  const draggable = ctx.draggable ?? true
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id,
    data: { kind: 'field', field },
    disabled: !draggable,
  })
  const added = ctx.isColumn(path, column.name)
  const type = TYPE_ICONS[column.logical_type]

  return (
    <li className="group flex items-center gap-1">
      <div
        ref={setNodeRef}
        {...(draggable ? { ...listeners, ...attributes, 'aria-roledescription': 'campo arrastável' } : {})}
        aria-label={`${label}${pathLabel ? ` (${pathLabel})` : ''}${draggable ? '. Arraste para a tabela.' : ''}`}
        onClick={draggable ? undefined : () => ctx.onAdd(field, column)}
        title={column.description ?? undefined}
        className={cn(
          'flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-sm text-slate-700 outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500',
          draggable ? 'cursor-grab' : 'cursor-pointer',
          isDragging && 'opacity-40',
          added && 'text-slate-500',
        )}
      >
        <TypeIcon type={column.logical_type} />
        <span className="sr-only">{type?.label}:</span>
        <span className="truncate">{label}</span>
      </div>
      {added ? (
        <span className="flex size-7 shrink-0 items-center justify-center text-brand-700" title="Já está na tabela">
          <Check aria-hidden className="size-4" />
          <span className="sr-only">{label} já está na tabela</span>
        </span>
      ) : (
        <button
          type="button"
          onClick={() => ctx.onAdd(field, column)}
          aria-label={ctx.actionLabel ? ctx.actionLabel(label) : `Incluir “${label}” na tabela`}
          className="flex size-7 shrink-0 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-brand-50 hover:text-brand-700 focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          <Plus aria-hidden className="size-4" />
        </button>
      )}
    </li>
  )
}

function LinkNode({ ctx, path, link }: { ctx: TreeContext; path: LinkStep[]; link: Relationship }) {
  const [open, setOpen] = useState(false)
  const target = ctx.tables.get(link.to_table_id)
  if (!target) return null
  const step: LinkStep = {
    via: link.pairs.map((p) => p.from_column.name),
    table: { schema: target.schema_name, table: target.name },
    name: link.name,
  }
  const Folder = open ? FolderOpen : FolderClosed
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-1.5 rounded-md px-1 py-1.5 text-left text-sm font-medium text-ink outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <ChevronRight aria-hidden className={cn('size-3.5 shrink-0 text-slate-400 transition-transform', open && 'rotate-90')} />
        <Folder aria-hidden className="size-4 shrink-0 text-brand-700" />
        <span className="truncate">{link.name}</span>
        {link.name !== link.to_table && <span className="truncate text-xs font-normal text-slate-500">{link.to_table}</span>}
      </button>
      {open && (
        <div className="ml-3 border-l border-slate-200 pl-2">
          <TableFields ctx={ctx} tableId={link.to_table_id} path={[...path, step]} />
        </div>
      )}
    </li>
  )
}

export function TableFields({ ctx, tableId, path }: { ctx: TreeContext; tableId: string; path: LinkStep[] }) {
  const detail = useCatalogTable(ctx.sourceId, tableId)
  if (detail.isPending) {
    return (
      <p role="status" className="flex items-center gap-2 px-2 py-1.5 text-xs text-slate-500">
        <Spinner className="size-3" /> Carregando campos…
      </p>
    )
  }
  if (detail.isError) return <p className="px-2 py-1.5 text-xs text-red-700">Não foi possível carregar os campos.</p>

  const needle = normalize(ctx.query.trim())
  const matches = (text: string) => !needle || normalize(text).includes(needle)
  const columns = detail.data.columns
    .filter((c) => c.enabled && !c.removed && USABLE.includes(c.logical_type) && (ctx.accept?.(c) ?? true))
    .filter((c) => matches(`${shownName(c)} ${c.description ?? ''}`))
  const links =
    path.length < MAX_DEPTH
      ? detail.data.references.filter(
          (r) => r.enabled && !r.broken && !r.removed && ctx.tables.get(r.to_table_id)?.enabled,
        )
      : []

  return (
    <ul className="flex flex-col">
      {columns.map((column) => (
        <FieldItem key={column.id} ctx={ctx} path={path} column={column} />
      ))}
      {links.map((link) => (
        <LinkNode key={link.id} ctx={ctx} path={path} link={link} />
      ))}
      {columns.length === 0 && links.length === 0 && (
        <li className="px-2 py-1.5 text-xs text-slate-500">{needle ? 'Nenhum campo com esse nome aqui.' : 'Sem campos liberados.'}</li>
      )}
    </ul>
  )
}

export function FieldTree({
  rootTable,
  ctx,
  onQuery,
  hint = 'Arraste um campo para a tabela ou clique em “+”. As pastas abrem os dados ligados.',
  footer,
}: {
  rootTable: TableSummary
  ctx: TreeContext
  onQuery: (query: string) => void
  hint?: string | null
  /** Depois dos campos, na mesma rolagem (ex.: os cálculos do relatório). */
  footer?: ReactNode
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="relative">
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-slate-400" />
        <Input
          type="search"
          aria-label="Buscar campo"
          placeholder="Buscar campo"
          value={ctx.query}
          onChange={(e) => onQuery(e.target.value)}
          className="h-8 pl-8 text-sm"
        />
      </div>
      <div className="relative min-h-0 flex-1 overflow-y-auto pr-1">
        <p className="px-1 pb-1 text-xs">
          <TableName table={rootTable} />
        </p>
        <TableFields ctx={ctx} tableId={rootTable.id} path={[]} />
        {footer}
      </div>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  )
}
