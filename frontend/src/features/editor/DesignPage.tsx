import { useDndContext, useDroppable } from '@dnd-kit/core'
import { SortableContext, horizontalListSortingStrategy, useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { AlertTriangle, ArrowDown, ArrowUp, MousePointerClick, Plus, Sheet, Trash2 } from 'lucide-react'
import { Suspense, lazy, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'

import type { LogicalType } from '@/features/catalog/types'
import { ReportImage } from '@/features/images/ReportImage'
import { WatermarkLayer } from '@/features/images/WatermarkLayer'
import { columnLetter } from '@/features/reports/column-letter'
import { tableLook } from '@/features/reports/table-style'
import { cn } from '@/lib/utils'

import { currentWidths, resizeColumn } from './appearance'
import {
  type Block,
  type ChartKind,
  type DataTableBlock,
  type Definition,
  FONT_SIZE_DEFAULT,
  type Format,
  type Inline,
  type TextBlock,
  mainDataset,
} from './definition'
import { TypeIcon } from './FieldTree'
import { type IssueMarks, blockKey } from './issues'
import { outputInfo } from './outputs'
import { aggregateLabel, columnInfo, type ColumnInfo, type TableLookup } from './resolve'
import { type Area, type BlockRef, KIND_LABELS, type NewBlockKind, canRemove, kindsFor, replaceBlock } from './layout'
import { columnId, sameRef, type Selection, tableEndId } from './selection'
import { type ValueInline, valueGroups, valueLabel } from './text'

// O Tiptap só carrega quando alguém vai editar um texto (deixa o editor abrir mais rápido).
const TextEditor = lazy(() => import('./TextEditor').then((module) => ({ default: module.TextEditor })))

/** Exemplos em cinza pelo tipo do campo: mostram o jeito da tabela, não dados reais. */
const SAMPLES: Record<LogicalType, [string, string]> = {
  text: ['Texto', 'Texto'],
  integer: ['123', '456'],
  decimal: ['1.234,56', '789,00'],
  date: ['31/12/2025', '01/06/2024'],
  datetime: ['31/12/2025 08:30', '01/06/2024 17:45'],
  time: ['08:30', '17:45'],
  boolean: ['Sim', 'Não'],
  binary: ['—', '—'],
  other: ['—', '—'],
}

/** Exemplos pelo formato escolhido (moeda, CPF…) ou pelo tipo do campo. */
const FORMAT_SAMPLES: Partial<Record<Format, [string, string]>> = {
  currency_brl: ['R$ 1.234,56', 'R$ 789,00'],
  percent: ['15,3%', '8%'],
  decimal: ['1.234,56', '789,00'],
  integer: ['1.234', '789'],
  cpf: ['000.000.000-00', '111.111.111-11'],
  cnpj: ['00.000.000/0000-00', '11.111.111/0001-11'],
  yes_no: ['Sim', 'Não'],
  date: ['31/12/2025', '01/06/2024'],
  time: ['08:30', '17:45'],
}

function sample(type: LogicalType | null, format: Format | null, row: number): string {
  const byFormat = format ? FORMAT_SAMPLES[format] : undefined
  if (byFormat) return byFormat[row] ?? ''
  return type ? (SAMPLES[type][row] ?? '') : '…'
}

const ALIGN: Record<string, string> = { left: 'text-left', center: 'text-center', right: 'text-right', justify: 'text-justify' }
const NUMERIC: (LogicalType | null)[] = ['integer', 'decimal']

function selectable(selected: boolean) {
  return cn(
    'cursor-pointer rounded-sm outline-none ring-offset-2 hover:ring-1 hover:ring-brand-200 focus-visible:ring-2 focus-visible:ring-brand-500',
    selected && 'ring-2 ring-brand-500 hover:ring-2 hover:ring-brand-500',
  )
}

function onActivate(handler: () => void) {
  return (event: KeyboardEvent) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      handler()
    }
  }
}

/** Texto com os valores dinâmicos como etiquetas (a prévia mostra os valores). */
function InlineDesign({ content, definition, lookup }: { content: Inline[]; definition: Definition; lookup: TableLookup }) {
  return content.map((inline, index) => {
    if (inline.type === 'text') {
      const marks = inline.marks ?? []
      return (
        <span
          key={index}
          className={cn(marks.includes('bold') && 'font-semibold', marks.includes('italic') && 'italic', marks.includes('underline') && 'underline')}
        >
          {inline.text}
        </span>
      )
    }
    return (
      <span key={index} className="mx-0.5 rounded bg-brand-50 px-1 py-px text-[0.9em] text-brand-800">
        {valueLabel(definition, inline, lookup)}
      </span>
    )
  })
}

/** Alinhamento que a coluna terá: o escolhido ou, no automático, números à direita. */
function columnAlign(align: string | null | undefined, type: LogicalType | null, format: Format | null): string {
  if (align) return align
  return NUMERIC.includes(type) || format === 'currency_brl' || format === 'percent' ? 'right' : 'left'
}

/**
 * Alça na borda direita do cabeçalho: arrastar muda a largura desta coluna e da vizinha. Só para
 * mouse e toque — pelo teclado, “Mais larga”/“Mais estreita” no painel da coluna.
 */
function ResizeHandle({ begin }: { begin: () => (deltaPct: number) => void }) {
  const drag = useRef<{ x: number; width: number; apply: (deltaPct: number) => void } | null>(null)
  return (
    <span
      aria-hidden
      title="Arraste para mudar a largura"
      className="absolute inset-y-0 -right-1.5 z-10 w-3 cursor-col-resize touch-none after:absolute after:inset-y-1 after:left-1/2 after:w-0.5 after:-translate-x-1/2 after:rounded after:bg-brand-400 after:opacity-0 hover:after:opacity-100"
      // Não deixa o arrastar da coluna (reordenar) nem o clique de seleção começarem aqui.
      onClick={(event) => event.stopPropagation()}
      onPointerDown={(event) => {
        event.stopPropagation()
        event.preventDefault()
        const table = event.currentTarget.closest('table')
        if (!table) return
        event.currentTarget.setPointerCapture(event.pointerId)
        drag.current = { x: event.clientX, width: table.getBoundingClientRect().width, apply: begin() }
      }}
      onPointerMove={(event) => {
        const current = drag.current
        if (current && current.width > 0) current.apply(((event.clientX - current.x) / current.width) * 100)
      }}
      onPointerUp={() => {
        drag.current = null
      }}
      onPointerCancel={() => {
        drag.current = null
      }}
    />
  )
}

function HeaderCell({
  block,
  info,
  align,
  width,
  className,
  problem,
  selected,
  onSelect,
  onResize,
}: {
  block: number
  info: ColumnInfo & { sort?: 'asc' | 'desc' | null }
  align: string
  width: number | null
  className: string
  problem: boolean
  selected: boolean
  onSelect: () => void
  /** Ausente na última coluna (a borda dela é a da tabela). */
  onResize?: () => (deltaPct: number) => void
}) {
  const { active } = useDndContext()
  const draggingField = active?.data.current?.kind === 'field'
  const { attributes, listeners, setNodeRef, transform, transition, isDragging, isOver } = useSortable({
    id: columnId(block, info.key),
    data: { kind: 'column', block, key: info.key },
  })
  const style: CSSProperties = { transform: CSS.Translate.toString(transform), transition, width: width ? `${width}%` : undefined }
  return (
    <th
      ref={setNodeRef}
      style={style}
      scope="col"
      {...attributes}
      {...listeners}
      aria-roledescription="coluna reordenável"
      aria-label={problem ? `Coluna ${info.title} (com pendência)` : `Coluna ${info.title}`}
      aria-pressed={selected}
      data-selected={selected || undefined}
      onClick={onSelect}
      // Enter seleciona; Espaço pega a coluna para mover com as setas (sensor de teclado).
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          onSelect()
        } else listeners?.onKeyDown?.(event)
      }}
      className={cn(
        'relative align-bottom font-semibold text-slate-700',
        className,
        ALIGN[align],
        selectable(selected),
        // O contorno não aparece em células de tabela: a seleção também pinta o fundo.
        selected ? 'bg-brand-50 text-brand-900' : 'hover:bg-slate-50',
        isDragging && 'z-10 bg-white opacity-80 shadow',
        draggingField && isOver && 'before:absolute before:inset-y-0 before:-left-0.5 before:w-1 before:rounded before:bg-brand-500',
      )}
    >
      <span className="inline-flex items-center gap-1">
        {problem ? (
          <AlertTriangle aria-hidden className="size-3.5 shrink-0 text-amber-600" />
        ) : (
          <TypeIcon type={info.type} className="text-slate-300" />
        )}
        {info.title}
        {info.sort && (
          <span className="text-brand-700" title={info.sort === 'asc' ? 'Ordem crescente' : 'Ordem decrescente'}>
            {info.sort === 'asc' ? '↑' : '↓'}
          </span>
        )}
      </span>
      {onResize && !isDragging && <ResizeHandle begin={onResize} />}
    </th>
  )
}

function EndZone({ block, empty, noRoot = false }: { block: number; empty: boolean; noRoot?: boolean }) {
  const { active } = useDndContext()
  const { setNodeRef, isOver } = useDroppable({ id: tableEndId(block), data: { kind: 'table-end', block } })
  const draggingField = active?.data.current?.kind === 'field'
  if (empty) {
    return (
      <div
        ref={setNodeRef}
        className={cn(
          'flex flex-col items-center gap-2 rounded-md border-2 border-dashed px-4 py-10 text-center text-sm text-slate-500',
          isOver ? 'border-brand-500 bg-brand-50 text-brand-800' : draggingField ? 'border-brand-300' : 'border-slate-300',
        )}
      >
        <MousePointerClick aria-hidden className="size-6 text-slate-400" />
        {noRoot
          ? 'Escolha a tabela base (em “Relatório”, à direita) para incluir campos.'
          : 'Arraste campos para cá, ou clique em “+” ao lado de um campo.'}
      </div>
    )
  }
  // Faixa à direita da tabela (fora dela, para as larguras das colunas somarem 100%).
  return <div ref={setNodeRef} aria-hidden className={cn('w-6 shrink-0 rounded-sm', draggingField && (isOver ? 'bg-brand-100' : 'bg-brand-50/60'))} />
}

function TableDesign({
  definition,
  table,
  block,
  lookup,
  selection,
  onSelect,
  actions,
  marks,
}: {
  definition: Definition
  table: DataTableBlock
  block: number
  lookup: TableLookup
  selection: Selection
  onSelect: (selection: Selection) => void
  actions: PageActions
  marks: IssueMarks
}) {
  const dataset = mainDataset(definition)
  // O tipo dos cálculos vem da expressão (columnInfo só conhece os campos do catálogo).
  const infos = table.columns.map((column) => {
    const info = columnInfo(definition, column, lookup)
    const type = info.calculated ? (outputInfo(definition, column.key, lookup)?.type ?? null) : info.type
    const sorted = dataset.sort?.find((s) => s.key === column.key)
    const format = column.format ?? null
    return {
      ...info,
      type,
      format,
      sort: sorted ? (sorted.dir ?? 'asc') : null,
      align: columnAlign(column.align, type, format),
      width: column.width_pct ?? null,
    }
  })
  // Planilha do Excel: grade com todas as linhas, colunas que não espremem (a tabela rola para os
  // lados) e as letras das colunas em cima, como no Excel.
  const excel = definition.page.output === 'excel'
  const hasWidths = !excel && infos.some((info) => info.width !== null)
  const look = tableLook(excel ? { ...table.style, lines: 'grid' } : table.style, hasWidths)
  const tableSelected = selection.kind === 'table' && selection.block === block
  const totals = table.totals ?? []
  const subtotals = table.group_subtotals ?? []
  const levels = (dataset.group_by ?? []).map((key) => outputInfo(definition, key, lookup)?.label ?? key)
  const shares = (table.shares ?? []).map((share) => share.label ?? share.key)
  const width = infos.length + shares.length

  // Começo de um arrastar de borda: guarda as larguras de agora (medidas, se ainda automáticas).
  const beginResize = (index: number) => () => {
    const start = currentWidths(table, block)
    const startDefinition = definition
    return (deltaPct: number) => actions.onChange(resizeColumn(startDefinition, block, index, deltaPct, start), `width:${block}`)
  }

  const sampleRows = [0, 1].map((row) => (
    <tr key={`row-${row}`} className={look.row(row)}>
      {infos.map((info) => (
        <td key={info.key} className={cn(look.cell, ALIGN[info.align], excel && 'whitespace-nowrap')}>
          {sample(info.type, info.format, row)}
        </td>
      ))}
      {shares.map((label) => (
        <td key={label} className={cn(look.cell, 'text-right')}>
          {row === 0 ? '12,5%' : '8,3%'}
        </td>
      ))}
    </tr>
  ))

  if (table.summary && levels.length > 0) {
    // Só os totais de cada grupo: como sai no relatório (uma linha por grupo). Na matriz, o
    // último agrupamento vira as colunas (dois exemplos), com a coluna “Total”.
    const pivot = Boolean(table.pivot) && levels.length >= 2
    const across = levels.at(-1) ?? ''
    const labels = pivot ? levels.slice(0, -1) : levels
    const heads = pivot
      ? [...labels, `${across} 1`, `${across} 2`, ...(table.pivot_change ? ['Var. %'] : []), 'Total']
      : [...levels, ...subtotals.map((key) => aggregateLabel(dataset, key)), ...shares]
    const sampleOf = (index: number, row: number) =>
      index < labels.length
        ? `exemplo ${row + 1}`
        : pivot && heads[index] === 'Var. %'
          ? row === 0 ? '+12%' : '-8%'
          : !pivot && index >= heads.length - shares.length
            ? row === 0 ? '63,2%' : '36,8%'
            : row === 0 ? '12' : '7'
    return (
      <section
        aria-label="Tabela de dados"
        data-selected={tableSelected || undefined}
        className={cn('relative my-3 p-1', tableSelected ? 'rounded-sm ring-2 ring-brand-500' : marks.tables.has(block) && 'rounded-sm ring-2 ring-amber-400')}
      >
        <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
          <button
            type="button"
            onClick={() => onSelect({ kind: 'table', block })}
            className="rounded px-1 outline-none hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-brand-500"
          >
            {pivot ? `Tabela · matriz, “${across}” nas colunas` : 'Tabela · só os totais, uma linha por grupo'}
          </button>
          <span>Exemplos em cinza</span>
        </div>
        <table className={look.table}>
          <thead>
            <tr>
              {heads.map((label, index) => (
                <th key={`${label}-${index}`} className={cn(look.head, index >= labels.length && 'text-right')}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody aria-hidden className="text-slate-400 italic">
            {[0, 1].map((row) => (
              <tr key={row} className={look.row(row)}>
                {heads.map((label, index) => (
                  <td key={`${label}-${index}`} className={cn(look.cell, index >= labels.length && 'text-right')}>
                    {sampleOf(index, row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {totals.length > 0 && (
            <tfoot>
              <tr className="bg-slate-900/[0.03] text-slate-500">
                <td colSpan={heads.length} className={cn(look.total, 'text-right')}>
                  Total geral: {totals.map((key) => aggregateLabel(dataset, key)).join(' · ')}
                </td>
              </tr>
            </tfoot>
          )}
        </table>
      </section>
    )
  }

  return (
    <section
      aria-label="Tabela de dados"
      data-selected={tableSelected || undefined}
      className={cn(
        'relative my-3 p-1',
        tableSelected ? 'rounded-sm ring-2 ring-brand-500' : marks.tables.has(block) && 'rounded-sm ring-2 ring-amber-400',
      )}
    >
      {!tableSelected && marks.tables.has(block) && <ProblemBadge className="absolute -top-2 -right-2" />}
      <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
        <button
          type="button"
          onClick={() => onSelect({ kind: 'table', block })}
          className="rounded px-1 outline-none hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          Tabela · uma linha por registro
        </button>
        {infos.length > 0 && <span>Exemplos em cinza</span>}
      </div>
      {infos.length === 0 ? (
        <EndZone block={block} empty noRoot={!dataset.root} />
      ) : (
        <div className="flex">
          <div className="min-w-0 flex-1 overflow-x-auto">
            <table className={cn(look.table, excel && 'w-max min-w-full')}>
              <thead>
                {excel && (
                  <tr aria-hidden>
                    {[...infos, ...shares].map((_, index) => (
                      <th key={index} className="border border-slate-200 bg-slate-100 py-0.5 text-center text-[10px] font-medium text-slate-400">
                        {columnLetter(index)}
                      </th>
                    ))}
                  </tr>
                )}
                <SortableContext items={infos.map((info) => columnId(block, info.key))} strategy={horizontalListSortingStrategy}>
                  <tr data-table-head={block}>
                    {infos.map((info, index) => (
                      <HeaderCell
                        key={info.key}
                        block={block}
                        info={info}
                        align={info.align}
                        width={info.width}
                        className={cn(look.head, excel && 'min-w-32 bg-slate-50 whitespace-nowrap')}
                        problem={marks.columns.has(`${block}:${info.key}`)}
                        selected={selection.kind === 'column' && selection.block === block && selection.key === info.key}
                        onSelect={() => onSelect({ kind: 'column', block, key: info.key })}
                        onResize={!excel && index < infos.length - 1 ? beginResize(index) : undefined}
                      />
                    ))}
                    {shares.map((label) => (
                      <th key={label} scope="col" className={cn(look.head, 'text-right')}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </SortableContext>
              </thead>
              <tbody aria-hidden className="text-slate-400 italic">
                {levels.map((label, level) => (
                  <tr key={`group-${level}`} className={cn(look.group, 'not-italic')}>
                    <td colSpan={width} className="pt-2 pb-1 font-semibold text-slate-600" style={{ paddingLeft: `${level * 1}rem` }}>
                      {label}: exemplo
                    </td>
                  </tr>
                ))}
                {sampleRows}
                {levels.length > 0 && subtotals.length > 0 && (
                  <tr className="bg-slate-900/[0.03] not-italic">
                    <td colSpan={width} className={cn(look.total, 'text-right')}>
                      Subtotal do grupo: {subtotals.map((key) => aggregateLabel(dataset, key)).join(' · ')}
                    </td>
                  </tr>
                )}
              </tbody>
              {totals.length > 0 && (
                <tfoot>
                  <tr className="bg-slate-900/[0.03] text-slate-500">
                    <td colSpan={width} className={cn(look.total, 'text-right')}>
                      Total geral: {totals.map((key) => aggregateLabel(dataset, key)).join(' · ')}
                    </td>
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
          <EndZone block={block} empty={false} />
        </div>
      )}
    </section>
  )
}

function ReadOnly({ children }: { children: ReactNode }) {
  return <div className="my-2 rounded-md border border-dashed border-slate-300 px-3 py-2 text-xs text-slate-500">{children}</div>
}

export interface PageActions {
  onChange: (definition: Definition, group?: string) => void
  onInsert: (area: Area, kind: NewBlockKind, after: number | null, section?: number) => void
  onMove: (ref: BlockRef, delta: -1 | 1) => void
  onRemove: (ref: BlockRef) => void
}

interface BlockProps {
  definition: Definition
  lookup: TableLookup
  selection: Selection
  onSelect: (selection: Selection) => void
  actions: PageActions
  rootLabel: string
  marks: IssueMarks
}

const refKey = blockKey

/** Sinal de pendência na folha (o que corrigir aparece na lista acima da folha). */
function ProblemBadge({ className }: { className?: string }) {
  return (
    <span title="Tem pendência: veja a lista acima da folha" className={cn('z-10 flex size-4 items-center justify-center rounded-full bg-amber-100 text-amber-700', className)}>
      <AlertTriangle aria-hidden className="size-3" />
    </span>
  )
}

/** Subir, descer e remover o bloco selecionado. */
function BlockActions({ props, refTo, label }: { props: BlockProps; refTo: BlockRef; label: string }) {
  const { actions, definition } = props
  return (
    <div role="group" aria-label={`Ações: ${label}`} className="absolute -top-3 -right-3 z-20 flex rounded-md border border-slate-200 bg-white shadow-sm">
      <IconAction label="Subir" onClick={() => actions.onMove(refTo, -1)}>
        <ArrowUp aria-hidden className="size-3.5" />
      </IconAction>
      <IconAction label="Descer" onClick={() => actions.onMove(refTo, 1)}>
        <ArrowDown aria-hidden className="size-3.5" />
      </IconAction>
      {canRemove(definition, refTo) && (
        <IconAction label={`Remover ${label.toLowerCase()}`} onClick={() => actions.onRemove(refTo)}>
          <Trash2 aria-hidden className="size-3.5" />
        </IconAction>
      )}
    </div>
  )
}

/** Moldura de um bloco selecionável, com subir/descer/remover quando selecionado. */
function Frame({
  props,
  refTo,
  label,
  children,
  className,
}: {
  props: BlockProps
  refTo: BlockRef
  label: string
  children: ReactNode
  className?: string
}) {
  const { selection, onSelect, marks } = props
  const selected = selection.kind === 'block' && sameRef(selection.ref, refTo)
  const problem = marks.blocks.has(blockKey(refTo))
  const select = () => {
    if (!selected) onSelect({ kind: 'block', ref: refTo })
  }
  return (
    <div
      role={selected ? undefined : 'button'}
      tabIndex={selected ? undefined : 0}
      aria-label={selected ? undefined : problem ? `${label} (com pendência)` : label}
      data-selected={selected || undefined}
      onClick={select}
      onKeyDown={selected ? undefined : onActivate(select)}
      className={cn(
        'group/frame relative',
        selected ? 'rounded-sm ring-2 ring-brand-500 ring-offset-4' : selectable(false),
        !selected && problem && 'ring-2 ring-amber-400 ring-offset-2',
        className,
      )}
    >
      {!selected && problem && <ProblemBadge className="absolute -top-2 -right-2" />}
      {selected && <BlockActions props={props} refTo={refTo} label={label} />}
      {children}
    </div>
  )
}

function IconAction({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onMouseDown={(event) => event.preventDefault()}
      onClick={(event) => {
        event.stopPropagation()
        onClick()
      }}
      className="flex size-7 items-center justify-center text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
    >
      {children}
    </button>
  )
}

const HEADING_SIZES: Record<number, string> = { 1: 'text-xl font-semibold', 2: 'text-lg font-semibold', 3: 'text-base font-semibold' }

function TextDesign({ props, refTo, block, inSection }: { props: BlockProps; refTo: BlockRef; block: TextBlock; inSection: boolean }) {
  const { definition, lookup, selection, actions } = props
  const selected = selection.kind === 'block' && sameRef(selection.ref, refTo)
  const style = cn(block.type === 'heading' ? cn('mt-2 mb-1', HEADING_SIZES[block.level ?? 1]) : 'my-1', ALIGN[block.align ?? 'left'])
  const label = (inline: ValueInline) => valueLabel(definition, inline, lookup)
  const shown = (
    <div className={cn(style, 'min-h-[1lh] whitespace-pre-wrap')}>
      {block.content.length > 0 ? (
        <InlineDesign content={block.content} definition={definition} lookup={lookup} />
      ) : (
        <span className="text-slate-300">{block.type === 'heading' ? 'Título' : 'Clique para escrever'}</span>
      )}
    </div>
  )
  return (
    <Frame props={props} refTo={refTo} label={block.type === 'heading' ? 'Título' : 'Texto'}>
      {selected ? (
        <Suspense fallback={shown}>
          <div className={style}>
            <TextEditor
              block={block}
              groups={valueGroups(definition, lookup, inSection)}
              label={label}
              onChange={(next, group) => actions.onChange(replaceBlock(definition, refTo, next), `${refKey(refTo)}:${group}`)}
              onEnter={() => actions.onInsert(refTo.area, 'paragraph', refTo.child ?? refTo.index, refTo.child === undefined ? undefined : refTo.index)}
            />
          </div>
        </Suspense>
      ) : (
        shown
      )}
    </Frame>
  )
}

/** Inclui um bloco no fim da área (ou da ficha); Subir/Descer mudam o lugar depois. */
function AddBlock({ props, area, section }: { props: BlockProps; area: Area; section?: number }) {
  const [open, setOpen] = useState(false)
  const kinds = kindsFor(area, section !== undefined)
  return (
    <div className="relative mt-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={(event) => {
          event.stopPropagation()
          setOpen(!open)
        }}
        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-slate-400 outline-none hover:bg-brand-50 hover:text-brand-700 focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <Plus aria-hidden className="size-3" /> {section !== undefined ? 'Adicionar na ficha' : `Adicionar ${area === 'body' ? 'no corpo' : area === 'header' ? 'no cabeçalho' : 'no rodapé'}`}
      </button>
      {open && (
        <div role="menu" className="absolute top-6 left-0 z-30 w-48 rounded-md border border-slate-200 bg-white py-1 shadow-lg">
          {kinds.map((kind) => (
            <button
              key={kind}
              type="button"
              role="menuitem"
              onClick={(event) => {
                event.stopPropagation()
                setOpen(false)
                props.actions.onInsert(area, kind, null, section)
              }}
              className="block w-full px-3 py-1.5 text-left text-sm hover:bg-brand-50"
            >
              {KIND_LABELS[kind]}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function BlockDesign({ props, area, index, block }: { props: BlockProps; area: Area; index: number; block: Block }) {
  const { definition, selection, onSelect, marks } = props
  const refTo: BlockRef = { area, index }
  switch (block.type) {
    case 'heading':
    case 'paragraph':
      return <TextDesign props={props} refTo={refTo} block={block} inSection={false} />
    case 'data_table':
      if (area === 'body' && block.dataset === mainDataset(definition).key) {
        return <TableDesign {...props} table={block} block={index} />
      }
      return <ReadOnly>Tabela de outro conjunto de dados</ReadOnly>
    case 'record_section': {
      const selected = selection.kind === 'block' && sameRef(selection.ref, refTo)
      const problem = marks.blocks.has(blockKey(refTo))
      return (
        <section
          aria-label={problem ? 'Ficha por registro (com pendência)' : 'Ficha por registro'}
          data-selected={selected || undefined}
          className={cn(
            'relative my-3 rounded-md border border-dashed p-3',
            selected ? 'border-brand-500 ring-2 ring-brand-500' : problem ? 'border-amber-400' : 'border-brand-300',
          )}
        >
          {selected && <BlockActions props={props} refTo={refTo} label="Ficha" />}
          {!selected && problem && <ProblemBadge className="absolute -top-2 -right-2" />}
          <button
            type="button"
            onClick={() => onSelect({ kind: 'block', ref: refTo })}
            className="mb-1 rounded px-1 text-[11px] text-brand-700 outline-none hover:bg-brand-50 focus-visible:ring-2 focus-visible:ring-brand-500"
          >
            Ficha · repete para cada registro de {props.rootLabel}
            {block.page_break_between ? ' · uma por página' : ''}
          </button>
          {block.content.map((child, position) => {
            const childRef: BlockRef = { area, index, child: position }
            return child.type === 'page_break' ? (
              <Frame key={position} props={props} refTo={childRef} label="Quebra de página">
                <PageBreakLine />
              </Frame>
            ) : (
              <TextDesign key={position} props={props} refTo={childRef} block={child} inSection />
            )
          })}
          <AddBlock props={props} area={area} section={index} />
        </section>
      )
    }
    case 'page_break':
      return (
        <Frame props={props} refTo={refTo} label="Quebra de página">
          <PageBreakLine />
        </Frame>
      )
    case 'page_number':
      return (
        <Frame props={props} refTo={refTo} label="Número da página">
          <p className={cn('text-[11px] text-slate-400', ALIGN[block.align ?? 'right'])}>Página X de Y</p>
        </Frame>
      )
    case 'chart': {
      const dataset = mainDataset(definition)
      const group = dataset.group_by?.[0]
      const groupLabel = group ? (outputInfo(definition, group, props.lookup)?.label ?? group) : null
      const value = dataset.aggregates?.find((a) => a.key === block.value)
      return (
        <Frame props={props} refTo={refTo} label="Gráfico">
          <ChartSketch kind={block.kind ?? 'column'} title={block.title ?? null} value={value?.label ?? block.value} group={groupLabel} />
        </Frame>
      )
    }
    case 'image':
      return (
        <Frame props={props} refTo={refTo} label="Imagem">
          <ReportImage imageId={block.image_id} widthPct={block.width_pct ?? 30} align={block.align ?? 'left'} alt={block.alt} />
        </Frame>
      )
  }
}

/** O gráfico na folha de desenho: o formato escolhido com valores de exemplo (os de verdade
 * aparecem na pré-visualização). */
function ChartSketch({ kind, title, value, group }: { kind: ChartKind; title: string | null; value: string; group: string | null }) {
  const bars = [0.55, 0.8, 0.4, 0.95, 0.65, 0.3]
  const color = 'var(--color-brand-600)'
  return (
    <figure className="my-2">
      {title && <figcaption className="mb-1 text-sm font-semibold">{title}</figcaption>}
      <svg viewBox="0 0 300 120" className="h-28 w-full max-w-md" aria-hidden>
        {kind === 'pie' ? (
          <>
            <circle cx="60" cy="60" r="52" fill={color} opacity="0.85" />
            <path d="M60,60 L60,8 A52,52 0 0 1 109,77 Z" fill="#1d4ed8" />
            <path d="M60,60 L109,77 A52,52 0 0 1 40,108 Z" fill="#ca8a04" />
            {[0, 1, 2].map((i) => (
              <rect key={i} x="140" y={30 + i * 22} width={90 - i * 20} height="8" rx="2" fill="#cbd5e1" />
            ))}
          </>
        ) : kind === 'bar' ? (
          bars.map((size, i) => <rect key={i} x="70" y={6 + i * 19} width={size * 220} height="12" rx="2" fill={color} />)
        ) : kind === 'line' ? (
          <polyline
            points={bars.map((size, i) => `${20 + i * 52},${110 - size * 100}`).join(' ')}
            fill="none"
            stroke={color}
            strokeWidth="3"
          />
        ) : (
          bars.map((size, i) => <rect key={i} x={14 + i * 48} y={112 - size * 104} width="30" height={size * 104} rx="2" fill={color} />)
        )}
      </svg>
      <p className="text-[11px] text-slate-500">
        {value}
        {group ? ` por ${group}` : ''} · valores de exemplo; os de verdade aparecem na pré-visualização
      </p>
    </figure>
  )
}

function PageBreakLine() {
  return (
    <div role="separator" aria-label="Quebra de página" className="my-4 flex items-center gap-3 text-[11px] text-slate-400">
      <span className="h-px flex-1 border-t border-dashed border-slate-300" />
      quebra de página
      <span className="h-px flex-1 border-t border-dashed border-slate-300" />
    </div>
  )
}

function Zone({ props, area, hint }: { props: BlockProps; area: Area; hint?: string }) {
  const blocks = props.definition.layout[area]
  return (
    <div
      data-sheet
      className={cn(
        area !== 'body' && 'rounded-sm border border-dashed border-slate-200 px-2 py-1',
        area === 'header' && 'mb-4',
        area === 'footer' && 'mt-6',
      )}
    >
      {hint && <p className="text-[10px] tracking-wide text-slate-400 uppercase">{hint}</p>}
      {blocks.map((block, index) => (
        <BlockDesign key={`${area}-${index}`} props={props} area={area} index={index} block={block} />
      ))}
      <AddBlock props={props} area={area} />
    </div>
  )
}

export function DesignPage({
  definition,
  lookup,
  selection,
  onSelect,
  actions,
  rootLabel,
  marks,
}: {
  definition: Definition
  lookup: TableLookup
  selection: Selection
  onSelect: (selection: Selection) => void
  actions: PageActions
  rootLabel: string
  /** Colunas, tabelas e blocos com pendência (da conferência). */
  marks: IssueMarks
}) {
  const [top, right, bottom, left] = definition.page.margins_mm
  const landscape = definition.page.orientation === 'landscape'
  const margins = `${top}mm ${right}mm ${bottom}mm ${left}mm`
  const props: BlockProps = { definition, lookup, selection, onSelect, actions, rootLabel, marks }
  // Tamanho da letra (padrão 9): o conteúdo aumenta ou diminui junto, na mesma largura útil.
  const letter = (definition.page.font_size ?? FONT_SIZE_DEFAULT) / FONT_SIZE_DEFAULT
  const lettered: CSSProperties | undefined = letter === 1 ? undefined : { zoom: letter, width: `${100 / letter}%` }
  const backToReport = (event: { target: EventTarget }) => {
    // Clique no fundo (fora dos blocos) volta para as opções do relatório.
    if (event.target instanceof HTMLElement && event.target.hasAttribute('data-sheet')) onSelect({ kind: 'report' })
  }

  if (definition.page.output === 'excel') {
    // Planilha: só as tabelas do corpo (o resto da folha A4 não vai para o Excel).
    const body = definition.layout.body
    const tables = body.flatMap((block, index) => (block.type === 'data_table' ? [index] : []))
    const others = body.length - tables.length + definition.layout.header.length + definition.layout.footer.length
    return (
      <section
        aria-label="Planilha do relatório"
        data-sheet
        onClick={backToReport}
        className="report-sheet relative w-full min-w-0 overflow-hidden rounded-md border border-slate-200 bg-white text-sm text-ink shadow-sm"
      >
        <p className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] text-slate-500">
          <Sheet aria-hidden className="size-3.5" /> Planilha do Excel · cada coluna vira uma coluna da planilha
        </p>
        <div data-sheet className="px-3 pb-3" style={lettered}>
          {tables.map((index) => (
            <BlockDesign key={`body-${index}`} props={props} area="body" index={index} block={body[index]!} />
          ))}
          {tables.length === 0 && <AddBlock props={props} area="body" />}
          {others > 0 && (
            <p className="mt-2 text-xs text-slate-500">
              {others === 1 ? '1 bloco da folha A4 (título, texto…) não vai' : `${others} blocos da folha A4 (títulos, textos…) não vão`} para a
              planilha.
            </p>
          )}
        </div>
      </section>
    )
  }

  return (
    <article
      aria-label="Folha do relatório"
      data-sheet
      onClick={backToReport}
      style={{ padding: margins }}
      className={cn(
        'report-sheet relative isolate mx-auto flex min-h-[297mm] w-full flex-col bg-white text-sm text-ink shadow-md',
        landscape ? 'max-w-[297mm] min-h-[210mm]' : 'max-w-[210mm]',
      )}
    >
      {definition.page.watermark && <WatermarkLayer mark={definition.page.watermark} margins={margins} />}
      <div data-sheet className="flex flex-1 flex-col" style={lettered}>
        <Zone props={props} area="header" hint="Cabeçalho · no topo de todas as páginas" />
        <div data-sheet className="flex-1">
          <Zone props={props} area="body" />
        </div>
        <Zone props={props} area="footer" hint="Rodapé · no fim de todas as páginas" />
      </div>
    </article>
  )
}
