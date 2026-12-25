import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, ZoomIn, ZoomOut } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'

import { ReportImage } from '@/features/images/ReportImage'
import { WatermarkLayer } from '@/features/images/WatermarkLayer'
import { readFlag, writeFlag } from '@/lib/storage'
import { cn } from '@/lib/utils'

import { Paginator, type PieceShape } from './paginate'
import type {
  Align,
  BlockOut,
  ChartOut,
  DataTableOut,
  RecordBlock,
  RenderedReport,
  TableItem,
  Cell,
  TextRun,
  Tone,
  TotalOut,
} from './types'
import { columnLetter } from './column-letter'
import { tableLook } from './table-style'

type TableLook = ReturnType<typeof tableLook>

/**
 * Desenha o relatório pronto em folhas do tamanho da página (A4, no sentido e com as margens do
 * relatório), uma por vez, com “‹ 1/7 ›” para trocar (e as setas do teclado) — como ficaria
 * impresso. Cada folha tem o cabeçalho e o rodapé
 * do relatório; quando o conteúdo chega ao fim da folha, continua na seguinte (a tabela repete os
 * títulos das colunas; nenhuma linha é cortada). Fica muito próximo do PDF, mas a paginação
 * oficial para imprimir é a do PDF. Todo texto vem da API e é mostrado como texto, nunca como HTML.
 *
 * Como: primeiro tudo é desenhado numa camada invisível com a largura útil da página, para medir
 * a altura de cada pedaço; depois os pedaços são distribuídos nas folhas (`paginate`).
 */

const PX_PER_MM = 96 / 25.4
const GAP = 12 // entre o cabeçalho (ou o rodapé) e o conteúdo, em px
const A4 = { width: 210, height: 297 }

const ALIGN: Record<Align, string> = {
  left: 'text-left',
  center: 'text-center',
  right: 'text-right',
  justify: 'text-justify',
}

const HEADING: Record<number, string> = {
  1: 'text-xl font-semibold tracking-tight',
  2: 'text-lg font-semibold',
  3: 'text-base font-semibold',
}

/** As cores das regras de destaque (as mesmas do PDF e do Excel). */
const TONES: Record<Tone, string> = {
  red: 'font-semibold text-red-700',
  green: 'font-semibold text-green-700',
  amber: 'font-semibold text-amber-700',
  blue: 'font-semibold text-blue-700',
}

// --- Pedaços ---------------------------------------------------------------------------------------

type Line =
  | { kind: 'row'; cells: Cell[]; stripe: number; tones?: (Tone | null)[] | null; total?: boolean }
  | { kind: 'group'; level: number; title: string; newPage?: boolean }
  | { kind: 'subtotal'; label: string; totals: TotalOut[] }
  | { kind: 'grand'; totals: TotalOut[] }

type Piece = PieceShape &
  (
    | { kind: 'block'; block: BlockOut | RecordBlock }
    | { kind: 'empty'; text: string }
    | { kind: 'line'; table: number; line: Line }
    | { kind: 'record'; content: RecordBlock[]; ruled: boolean }
  )

function tableLines(items: TableItem[], pagePerGroup = false): Line[] {
  return items.flatMap((item, index): Line[] =>
    item.type === 'row'
      ? [{ kind: 'row', cells: item.cells, stripe: index, tones: item.tones, total: item.total }]
      : [
          // Uma página por grupo: cada grupo de fora (menos o primeiro) começa uma folha.
          { kind: 'group', level: item.level, title: item.title, newPage: pagePerGroup && item.level === 1 && index > 0 },
          ...tableLines(item.items),
          ...(item.subtotals.length > 0
            ? [{ kind: 'subtotal' as const, label: `Subtotal de ${item.value.text}`, totals: item.subtotals }]
            : []),
        ],
  )
}

/** O corpo do relatório em pedaços que não se cortam ao meio. */
function toPieces(body: BlockOut[]): { pieces: Piece[]; tables: DataTableOut[] } {
  const pieces: Piece[] = []
  const tables: DataTableOut[] = []
  let breakNext = false
  const add = (piece: Piece) => {
    pieces.push({ ...piece, breakBefore: breakNext || piece.breakBefore })
    breakNext = false
  }
  for (const block of body) {
    if (block.type === 'page_break') {
      breakNext = true
    } else if (block.type === 'data_table') {
      // Avisos do sistema (“Mostrando X de Y…”, “N registros”) não entram na folha.
      if (block.empty_message) {
        add({ kind: 'empty', text: block.empty_message })
        continue
      }
      const table = tables.push(block) - 1
      for (const line of tableLines(block.items, block.page_per_group)) {
        add({ kind: 'line', table, line, keepWithNext: line.kind === 'group', breakBefore: line.kind === 'group' && line.newPage })
      }
      if (block.totals.length > 0) add({ kind: 'line', table, line: { kind: 'grand', totals: block.totals } })
    } else if (block.type === 'record_section') {
      if (block.empty_message) {
        add({ kind: 'empty', text: block.empty_message })
        continue
      }
      block.records.forEach((record, index) => {
        // Uma ficha por folha, ou uma linha separando as fichas.
        if (index > 0 && block.page_break_between) breakNext = true
        let content: RecordBlock[] = []
        let ruled = index > 0 && !block.page_break_between
        const flush = () => {
          if (content.length > 0) add({ kind: 'record', content, ruled })
          content = []
          ruled = false
        }
        for (const inner of record.content) {
          if (inner.type === 'page_break') {
            flush()
            breakNext = true
          } else {
            content.push(inner)
          }
        }
        flush()
      })
    } else {
      add({ kind: 'block', block })
    }
  }
  return { pieces, tables }
}

// --- Desenho ---------------------------------------------------------------------------------------

/** A folha em que o bloco está (para o “Página X de Y”); sem folha, está sendo medido. */
const PageContext = createContext<{ number: number; total: number; done: boolean } | null>(null)

function Runs({ content }: { content: TextRun[] }) {
  return content.map((run, index) => (
    <span
      key={index}
      className={cn(
        run.marks.includes('bold') && 'font-semibold',
        run.marks.includes('italic') && 'italic',
        run.marks.includes('underline') && 'underline',
      )}
    >
      {run.text}
    </span>
  ))
}

function PageNumber({ align }: { align: Align }) {
  const page = useContext(PageContext)
  return (
    <p className={cn('text-[11px] text-slate-400', ALIGN[align])}>
      {page ? (page.done ? `Página ${page.number} de ${page.total}` : `Página ${page.number}`) : 'Página 9.999 de 9.999'}
    </p>
  )
}

function Block({ block }: { block: BlockOut | RecordBlock }) {
  switch (block.type) {
    case 'heading': {
      const Tag = `h${Math.min(block.level + 1, 6)}` as 'h2'
      return (
        <Tag className={cn('mt-2 mb-1', HEADING[block.level] ?? HEADING[3], ALIGN[block.align])}>
          <Runs content={block.content} />
        </Tag>
      )
    }
    case 'paragraph':
      return (
        <p className={cn('my-1 min-h-[1lh] whitespace-pre-wrap', ALIGN[block.align])}>
          <Runs content={block.content} />
        </p>
      )
    case 'page_number':
      return <PageNumber align={block.align} />
    case 'image':
      return <ReportImage imageId={block.image_id} widthPct={block.width_pct} align={block.align} alt={block.alt} />
    case 'chart':
      return <Chart chart={block} />
    default:
      // Quebras viram folha nova; tabelas e fichas são desenhadas em pedaços (ver `toPieces`).
      return null
  }
}

/** O gráfico: o desenho do servidor (SVG) como imagem, sem rodar nada dele; os valores também
 * vão em texto para leitores de tela. */
function Chart({ chart }: { chart: ChartOut }) {
  const size = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(chart.svg)
  const alt = chart.title ?? `${chart.value_label} por ${chart.group_label}`
  return (
    <figure className="my-2">
      <img
        src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(chart.svg)}`}
        alt={alt}
        width={size?.[1]}
        height={size?.[2]}
        // O gráfico vem pronto do servidor, em fundo branco (o mesmo do PDF). No escuro, as cores se
        // invertem mantendo o tom, e o fundo (preto, depois de invertido) some na folha.
        className="h-auto w-full max-w-[640px] dark:mix-blend-lighten dark:hue-rotate-180 dark:invert"
      />
      <ul className="sr-only">
        {chart.points.map((point, index) => (
          <li key={index}>
            {point.label}: {point.text}
          </li>
        ))}
      </ul>
      {chart.notice && <figcaption className="mt-1 text-[11px] text-slate-500">{chart.notice}</figcaption>}
    </figure>
  )
}

// Classes das partes da tabela: as mesmas no desenho (React) e na medição rápida (HTML pronto).
const cls = {
  frame: 'flow-root py-1.5',
  // No menor tamanho (`squeezed`), as colunas de texto ficam mais estreitas que as palavras: quebram.
  table: (look: TableLook, fixed: boolean, squeezed = false) =>
    cn(look.table, fixed && 'table-fixed', squeezed && '[&_td]:[overflow-wrap:anywhere] [&_th]:[overflow-wrap:anywhere]'),
  head: (look: TableLook, align: Align) => cn(look.head, 'align-bottom font-semibold text-slate-700', ALIGN[align]),
  // Números e valores (alinhados à direita) não quebram; textos quebram entre palavras.
  cell: (look: TableLook, align: Align | undefined) =>
    cn(look.cell, 'align-top tabular-nums', align === 'right' ? cn('text-right', look.nowrap) : ALIGN[align ?? 'left']),
  group: (level: number) => cn('pt-3 pb-1 text-left font-semibold text-ink', level > 1 && 'text-slate-700'),
  groupIndent: (level: number) => `${(level - 1) * 1}rem`,
  totals: (grand: boolean) => cn('bg-slate-900/[0.03] font-medium', grand && 'border-t-2 border-slate-300'),
  totalsCell: (look: TableLook) => cn(look.total, 'text-right'),
  total: 'ml-4 inline-block whitespace-nowrap',
}

const fixedWidths = (table: DataTableOut, widths: number[] | undefined): widths is number[] =>
  Boolean(widths && widths.length === table.columns.length && widths.every((w) => w > 0))

function Totals({
  label,
  totals,
  columns,
  look,
  grand = false,
  index,
}: {
  label: string
  totals: TotalOut[]
  columns: number
  look: TableLook
  grand?: boolean
  index: number
}) {
  return (
    <tr data-piece={index} className={cls.totals(grand)}>
      <td colSpan={columns} className={cls.totalsCell(look)}>
        <span className="text-slate-500">{label}</span>
        {totals.map((total) => (
          <span key={total.key} className={cls.total}>
            {total.label}: <span className="tabular-nums">{total.cell.text}</span>
          </span>
        ))}
      </td>
    </tr>
  )
}

// O maior valor (absoluto) de cada coluna com barra de dados — a barra cheia —, por tabela.
const barMaxes = new WeakMap<DataTableOut, (number | null)[]>()

const numberOf = (cell: Cell) => {
  const value = typeof cell.value === 'number' || typeof cell.value === 'string' ? Number(cell.value) : NaN
  return Number.isFinite(value) ? Math.abs(value) : null
}

function barMax(table: DataTableOut): (number | null)[] {
  let found = barMaxes.get(table)
  if (found) return found
  const marked = table.columns.map((column) => Boolean(column.data_bar))
  found = marked.map(() => null as number | null)
  if (marked.some(Boolean)) {
    const visit = (items: TableItem[]) => {
      for (const item of items) {
        if (item.type === 'group') visit(item.items)
        else if (!item.total)
          item.cells.forEach((cell, index) => {
            const number = marked[index] ? numberOf(cell) : null
            if (number !== null) found![index] = Math.max(found![index] ?? 0, number)
          })
      }
    }
    visit(table.items)
  }
  barMaxes.set(table, found)
  return found
}

/** A barrinha atrás do número (barra de dados), se a coluna tiver. */
function barStyle(table: DataTableOut, column: number, cell: Cell, total = false): CSSProperties | undefined {
  if (total || !table.columns[column]?.data_bar) return undefined
  const whole = barMax(table)[column]
  const number = numberOf(cell)
  if (!whole || number === null) return undefined
  const width = `${((number / whole) * 100).toFixed(1)}%`
  return { background: `linear-gradient(to right, rgb(147 197 253 / 0.55) ${width}, transparent ${width})` }
}

function TableLineRow({ table, line, look, index }: { table: DataTableOut; line: Line; look: TableLook; index: number }) {
  const width = table.columns.length
  switch (line.kind) {
    case 'row':
      return (
        <tr data-piece={index} className={cn(look.row(line.stripe), line.total && 'font-semibold')}>
          {line.cells.map((cell, column) => {
            const tone = line.tones?.[column]
            return (
              <td
                key={column}
                className={cn(cls.cell(look, table.columns[column]?.align), tone && TONES[tone])}
                style={barStyle(table, column, cell, line.total)}
              >
                {cell.text}
              </td>
            )
          })}
        </tr>
      )
    case 'group':
      return (
        <tr data-piece={index} className={look.group}>
          <th colSpan={width} scope="rowgroup" className={cls.group(line.level)} style={{ paddingLeft: cls.groupIndent(line.level) }}>
            {line.title}
          </th>
        </tr>
      )
    case 'subtotal':
      return <Totals label={line.label} totals={line.totals} columns={width} look={look} index={index} />
    case 'grand':
      return <Totals label="Total geral" totals={line.totals} columns={width} look={look} grand index={index} />
  }
}

/** Um trecho da tabela (numa folha): os títulos das colunas e as linhas dele. */
function TableFrame({
  table,
  index,
  lines,
  widths,
  scale,
}: {
  table: DataTableOut
  index: number
  lines: { index: number; line: Line }[]
  /** Larguras medidas (px): as folhas usam as mesmas, para as colunas não mudarem de uma para outra. */
  widths?: number[]
  /** Tabela mais larga que a folha: encolhe inteira (letra e espaços) até caber. */
  scale?: number
}) {
  const hasWidths = table.columns.some((c) => c.width_pct !== null)
  const fixed = fixedWidths(table, widths)
  const look = tableLook(table.style, hasWidths)
  return (
    <div data-table={index} className={cls.frame} style={scale && scale < 1 ? { zoom: scale } : undefined}>
      <table className={cls.table(look, fixed, scale !== undefined && scale <= MIN_TABLE_SCALE)}>
        {fixed && (
          <colgroup>
            {widths.map((width, column) => (
              <col key={column} style={{ width }} />
            ))}
          </colgroup>
        )}
        <thead>
          <tr>
            {table.columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={cls.head(look, column.align)}
                style={!fixed && column.width_pct ? { width: `${column.width_pct}%` } : undefined}
              >
                {column.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map(({ index: position, line }) => (
            <TableLineRow key={position} table={table} line={line} look={look} index={position} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Elemento com classe, atributos e filhos (texto entra sempre como texto, nunca como HTML). */
function el(tag: string, className: string, attrs: Record<string, string> = {}, ...children: (Node | string)[]): HTMLElement {
  const node = document.createElement(tag)
  if (className) node.className = className
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value)
  node.append(...children)
  return node
}

/**
 * O mesmo trecho de tabela do `TableFrame`, montado direto no DOM: só para medir (camada
 * invisível). Montar milhares de linhas assim é muitas vezes mais rápido que pelo React; as
 * classes são as mesmas (`cls`), então as alturas batem com as das folhas.
 */
function buildFrame(
  table: DataTableOut,
  index: number,
  lines: { index: number; line: Line }[],
  widths: number[] | undefined,
  scale: number | undefined,
): HTMLElement {
  const hasWidths = table.columns.some((c) => c.width_pct !== null)
  const fixed = fixedWidths(table, widths)
  const look = tableLook(table.style, hasWidths)
  const width = String(table.columns.length)
  const cells = table.columns.map((column) => cls.cell(look, column.align))
  const totals = (label: string, items: TotalOut[], grand: boolean, at: number) =>
    el(
      'tr',
      cls.totals(grand),
      { 'data-piece': String(at) },
      el(
        'td',
        cls.totalsCell(look),
        { colspan: width },
        el('span', 'text-slate-500', {}, label),
        ...items.map((t) => el('span', cls.total, {}, `${t.label}: `, el('span', 'tabular-nums', {}, t.cell.text))),
      ),
    )
  const body = el('tbody', '')
  for (const { index: at, line } of lines) {
    if (line.kind === 'row') {
      const row = el('tr', cn(look.row(line.stripe), line.total && 'font-semibold'), { 'data-piece': String(at) })
      line.cells.forEach((cell, column) => row.append(el('td', cells[column] ?? '', {}, cell.text)))
      body.append(row)
    } else if (line.kind === 'group') {
      body.append(
        el(
          'tr',
          look.group,
          { 'data-piece': String(at) },
          el('th', cls.group(line.level), { colspan: width, scope: 'rowgroup', style: `padding-left:${cls.groupIndent(line.level)}` }, line.title),
        ),
      )
    } else {
      body.append(totals(line.kind === 'grand' ? 'Total geral' : line.label, line.totals, line.kind === 'grand', at))
    }
  }
  const tableNode = el('table', cls.table(look, fixed, scale !== undefined && scale <= MIN_TABLE_SCALE))
  if (fixed) tableNode.append(el('colgroup', '', {}, ...widths.map((w) => el('col', '', { style: `width:${w}px` }))))
  const head = el('tr', '')
  for (const column of table.columns) {
    head.append(
      el('th', cls.head(look, column.align), { scope: 'col', ...(!fixed && column.width_pct ? { style: `width:${column.width_pct}%` } : {}) }, column.title),
    )
  }
  tableNode.append(el('thead', '', {}, head), body)
  return el('div', cls.frame, { 'data-table': String(index), ...(scale && scale < 1 ? { style: `zoom:${scale}` } : {}) }, tableNode)
}

function PieceView({ piece, index }: { piece: Piece; index: number }) {
  let content: ReactNode
  switch (piece.kind) {
    case 'block':
      content = <Block block={piece.block} />
      break
    case 'record':
      content = (
        <div className={cn(piece.ruled && 'mt-3 border-t border-slate-200 pt-3')}>
          {piece.content.map((inner, position) => (
            <Block key={position} block={inner} />
          ))}
        </div>
      )
      break
    case 'line':
      return null
  }
  return (
    <div data-piece={index} className="flow-root">
      {content}
    </div>
  )
}

type Segment = { piece: Piece; index: number } | { table: number; lines: { index: number; line: Line }[] }

/** Trechos: um pedaço solto, ou as linhas seguidas de uma mesma tabela. */
function segmentsOf(indexes: number[], pieces: Piece[]): Segment[] {
  const segments: Segment[] = []
  for (const index of indexes) {
    const piece = pieces[index]
    if (!piece) continue
    const last = segments.at(-1)
    if (piece.kind !== 'line') segments.push({ piece, index })
    else if (last && 'table' in last && last.table === piece.table) last.lines.push({ index, line: piece.line })
    else segments.push({ table: piece.table, lines: [{ index, line: piece.line }] })
  }
  return segments
}

function Pieces({
  indexes,
  pieces,
  tables,
  widths,
  scales,
  fast = false,
}: {
  indexes: number[]
  pieces: Piece[]
  tables: DataTableOut[]
  widths?: Record<number, number[]>
  scales?: Record<number, number>
  /** Só para medir: as tabelas como HTML pronto (bem mais rápido com milhares de linhas). */
  fast?: boolean
}) {
  const segments = segmentsOf(indexes, pieces)
  return segments.map((segment) => {
    if (!('table' in segment)) return <PieceView key={segment.index} piece={segment.piece} index={segment.index} />
    const table = tables[segment.table]
    const first = segment.lines[0]?.index ?? 0
    if (!table) return null
    // Medindo: um lugar vazio que a medição preenche com o trecho montado direto no DOM.
    if (fast) return <div key={`t${first}`} data-fast-frame={first} />
    return (
      <TableFrame
        key={`t${first}`}
        table={table}
        index={segment.table}
        lines={segment.lines}
        widths={widths?.[segment.table]}
        scale={scales?.[segment.table]}
      />
    )
  })
}

function Band({ blocks, where }: { blocks: BlockOut[]; where: 'header' | 'footer' }) {
  const Tag = where
  return (
    <Tag data-band={where} className={cn('flow-root', where === 'header' ? 'border-b border-slate-100 pb-2' : 'border-t border-slate-100 pt-2')}>
      {blocks.map((block, index) => (
        <Block key={index} block={block} />
      ))}
    </Tag>
  )
}

// --- Medir e paginar -------------------------------------------------------------------------------

/** Menor tamanho a que uma tabela larga encolhe (abaixo disso, a letra fica pequena demais). */
const MIN_TABLE_SCALE = 0.6
/** O último recurso, com colunas demais (melhor letra pequena que tabela cortada). */
const LAST_RESORT_SCALE = 0.3
/** Largura mínima (px na tela) de uma coluna de texto espremida. */
const TEXT_MIN_WIDTH = 64

/**
 * As larguras das colunas de uma tabela recém-montada (sem zoom) e, se ela passa da largura da
 * folha (muitas colunas, palavras longas), quanto encolher a tabela inteira para caber — como o
 * “ajustar à largura da página” das planilhas: nada quebra no meio de uma data ou de um valor.
 * Se nem assim cabe, as colunas de texto estreitam e quebram onde precisar.
 */
function fitTable(frame: HTMLElement, contentWidth: number, letter: number): { widths: number[]; scale: number } {
  // Medidas na tela (com o tamanho da letra); as larguras guardadas são as de antes dele (CSS).
  const visual = [...frame.querySelectorAll('thead th')].map((th) => th.getBoundingClientRect().width)
  const widths = visual.map((width) => width / letter)
  const total = visual.reduce((sum, width) => sum + width, 0)
  if (total <= contentWidth + 0.5) return { widths, scale: 1 }
  const scale = contentWidth / total
  if (scale >= MIN_TABLE_SCALE) return { widths, scale: Math.floor(scale * 1000) / 1000 }
  // Mesmo no menor tamanho não cabe: as colunas de texto dividem o que sobra (cada uma com um
  // mínimo para não virar uma letra por linha); se nem assim cabe, encolhe mais (até 30%) —
  // letra pequena, mas nada sai da folha.
  const heads = [...frame.querySelectorAll<HTMLElement>('thead th')]
  const rigid = heads.map((th) => th.classList.contains('text-right'))
  const fixedSum = visual.reduce((sum, width, i) => sum + (rigid[i] ? width : 0), 0)
  const flexSum = total - fixedSum
  const texts = rigid.filter((r) => !r).length
  const least = fixedSum + texts * TEXT_MIN_WIDTH
  const fitScale = least * MIN_TABLE_SCALE > contentWidth ? Math.max(LAST_RESORT_SCALE, contentWidth / least) : MIN_TABLE_SCALE
  const room = contentWidth / fitScale
  const factor = flexSum > 0 ? Math.max(0, room - fixedSum) / flexSum : 0
  const fitted = visual.map((width, i) => (rigid[i] ? width : Math.max(TEXT_MIN_WIDTH, width * factor)) / letter)
  return { widths: fitted, scale: Math.floor(fitScale * 1000) / 1000 }
}

/** Pedaços medidos por vez (relatório grande): entre um bloco e outro a tela respira. */
const CHUNK = 3000

interface Layout {
  report: RenderedReport
  version: number
  pieces: Piece[]
  tables: DataTableOut[]
  pages: number[][]
  widths: Record<number, number[]>
  scales: Record<number, number>
  /** Todas as folhas prontas (senão, ainda medindo os próximos blocos). */
  done: boolean
}

/** Medição em andamento de um relatório (os blocos vão somando aqui). */
interface Measuring {
  report: RenderedReport
  version: number
  paginator: Paginator | null
  heights: number[]
  extra: Record<number, number>
  widths: Record<number, number[]>
  /** Tabelas mais largas que a folha: quanto cada uma encolhe para caber (ver `fitTable`). */
  scales: Record<number, number>
}

const height = (element: Element | null) => element?.getBoundingClientRect().height ?? 0

/** As imagens da camada de medida já carregaram (ou falharam)? */
function imagesReady(layer: HTMLElement, expected: number): boolean {
  const done = [...layer.querySelectorAll('img')].filter((img) => img.complete).length
  const failed = layer.querySelectorAll('[aria-label="Imagem indisponível"]').length
  return done + failed >= expected
}

// Os gráficos não entram: o tamanho vem no próprio `<img>` (largura e altura do desenho).
const isImage = (piece: Piece) => piece.kind === 'block' && piece.block.type === 'image'
const bandImages = (report: RenderedReport) => [...report.header, ...report.footer].filter((block) => block.type === 'image').length

/** O espaço disponível para a folha (largura e altura), acompanhando o tamanho da janela. */
function useRoom() {
  const box = useRef<HTMLDivElement>(null)
  const [room, setRoom] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const element = box.current
    if (!element || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setRoom({ width: entry.contentRect.width, height: entry.contentRect.height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return { box, room }
}

/** Preferência de quem vê: a folha em tamanho real (rolando por dentro) em vez de inteira. */
const REAL_SIZE_KEY = 'relatai:report-real-size'
/** Folga em volta da folha (a sombra aparece inteira). */
const ROOM_PAD = 24

const PAGER_BUTTON = 'rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30 disabled:hover:bg-transparent'

/** «  ‹  [ 12 ] / 1.712  ›  » — com muitas folhas, dá para digitar o número. */
function Pager({ current, total, done, go }: { current: number; total: number; done: boolean; go: (index: number) => void }) {
  const [typed, setTyped] = useState<string | null>(null)
  const jump = () => {
    const number = Number(typed)
    if (Number.isInteger(number) && number >= 1) go(number - 1)
    setTyped(null)
  }
  const label = `Folha ${current + 1} de ${total.toLocaleString('pt-BR')}${done ? '' : ' (montando as próximas)'}`
  return (
    <nav aria-label="Folhas do relatório" className="flex items-center gap-1 text-sm text-slate-700">
      <button type="button" aria-label="Primeira folha" onClick={() => go(0)} disabled={current === 0} className={cn(PAGER_BUTTON, 'hidden sm:block')}>
        <ChevronsLeft aria-hidden className="size-4" />
      </button>
      <button type="button" aria-label="Folha anterior" onClick={() => go(current - 1)} disabled={current === 0} className={PAGER_BUTTON}>
        <ChevronLeft aria-hidden className="size-4" />
      </button>
      <input
        aria-label="Ir para a folha"
        inputMode="numeric"
        value={typed ?? String(current + 1)}
        onChange={(event) => setTyped(event.target.value.replace(/\D/g, ''))}
        onFocus={(event) => event.target.select()}
        onBlur={jump}
        onKeyDown={(event) => {
          if (event.key === 'Enter') event.currentTarget.blur()
          if (event.key === 'Escape') {
            setTyped(null)
            event.currentTarget.blur()
          }
        }}
        className="h-7 w-14 rounded-md border border-slate-200 bg-white text-center tabular-nums outline-none focus-visible:border-brand-500"
      />
      <span aria-live="polite" aria-label={label} className="tabular-nums text-slate-500">
        / {total.toLocaleString('pt-BR')}
        {done ? '' : '…'}
      </span>
      <button type="button" aria-label="Próxima folha" onClick={() => go(current + 1)} disabled={current >= total - 1} className={PAGER_BUTTON}>
        <ChevronRight aria-hidden className="size-4" />
      </button>
      <button
        type="button"
        aria-label="Última folha"
        onClick={() => go(total - 1)}
        disabled={current >= total - 1}
        className={cn(PAGER_BUTTON, 'hidden sm:block')}
      >
        <ChevronsRight aria-hidden className="size-4" />
      </button>
    </nav>
  )
}

/**
 * `fit`: a tela do relatório pronto — a folha inteira cabe na área (sem rolar a página). Em cima,
 * `lead` à esquerda e, no meio, uma barra arredondada: as folhas, `tools` e
 * “Tamanho real” / “Folha inteira”.
 * Sem `fit` (prévia do editor): as folhas na largura disponível; em cima, a mesma barra
 * arredondada, só com as folhas.
 */
interface ViewProps {
  report: RenderedReport
  className?: string
  fit?: boolean
  lead?: ReactNode
  tools?: ReactNode
}

/** O relatório pronto: em folhas A4 ou, no formato planilha do Excel, numa grade com rolagem. */
export function ReportView(props: ViewProps) {
  return props.report.page.output === 'excel' ? <SpreadsheetView {...props} /> : <SheetView {...props} />
}

/** Linhas mostradas por vez na planilha (o Excel baixado traz todas). */
const GRID_STEP = 300

/**
 * Planilha: as tabelas do relatório numa grade, como no Excel — letras das colunas, títulos fixos
 * no topo, número das linhas fixo à esquerda, colunas que não espremem (a grade rola para os
 * lados) e 300 linhas por vez (“Mostrar mais”).
 */
function SpreadsheetView({ report, className, fit = false, lead, tools }: ViewProps) {
  const tables = report.body.filter((block): block is DataTableOut => block.type === 'data_table')
  const letter = (report.page.font_size ?? 9) / 9
  // Uma tabela só, na tela do relatório pronto: a grade ocupa a altura toda.
  const fill = fit && tables.length === 1
  const grids = tables.map((table, index) => <SpreadsheetGrid key={index} table={table} letter={letter} fill={fill} />)
  if (!fit) return <div className={cn('flex w-full flex-col gap-4', className)}>{grids}</div>
  return (
    <div className={cn('relative flex min-h-0 w-full flex-col gap-3', className)}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 xl:grid xl:grid-cols-[minmax(max-content,1fr)_auto_minmax(0,1fr)]">
        <div className="flex flex-wrap items-center gap-2 whitespace-nowrap">{lead}</div>
        <div className="order-last flex w-full justify-center xl:order-none xl:w-auto">
          {tools && (
            <div
              role="toolbar"
              aria-label="Relatório pronto"
              className="flex max-w-full flex-wrap items-center justify-center gap-1 rounded-xl border border-slate-200 bg-surface px-2 py-0.5 text-sm text-slate-700"
            >
              {tools}
            </div>
          )}
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto">{grids}</div>
    </div>
  )
}

function SpreadsheetGrid({ table, letter, fill }: { table: DataTableOut; letter: number; fill: boolean }) {
  const [limit, setLimit] = useState(GRID_STEP)
  const look = tableLook({ ...table.style, lines: 'grid' }, false)
  const lines = useMemo(() => {
    const all = tableLines(table.items)
    return table.totals.length > 0 ? [...all, { kind: 'grand' as const, totals: table.totals }] : all
  }, [table])
  const width = table.columns.length
  const number = 'sticky left-0 z-[1] border border-slate-200 bg-slate-50 px-2 text-right text-[10px] text-slate-400 tabular-nums'
  return (
    <section
      aria-label="Planilha"
      className={cn('flex min-h-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-surface', fill ? 'flex-1' : 'max-h-[75svh]')}
    >
      {table.empty_message ? (
        <p className="p-4 text-sm text-slate-500">{table.empty_message}</p>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto">
          <table className={cn(look.table, 'w-max min-w-full')} style={letter === 1 ? undefined : { zoom: letter }}>
            <thead className="sticky top-0 z-[2]">
              <tr aria-hidden>
                <th className={cn(number, 'bg-slate-100')} />
                {table.columns.map((column, index) => (
                  <th key={column.key} className="border border-slate-200 bg-slate-100 py-0.5 text-center text-[10px] font-medium text-slate-400">
                    {columnLetter(index)}
                  </th>
                ))}
              </tr>
              <tr>
                <th aria-hidden className={number}>
                  1
                </th>
                {table.columns.map((column) => (
                  <th key={column.key} scope="col" className={cn(cls.head(look, column.align), 'min-w-24 bg-slate-50 whitespace-nowrap')}>
                    {column.title}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {lines.slice(0, limit).map((line, index) => {
                // O número da linha, como no Excel (a linha 1 é a dos títulos).
                const head = (
                  <td aria-hidden className={number}>
                    {index + 2}
                  </td>
                )
                if (line.kind === 'row') {
                  return (
                    <tr key={index} className={cn(look.row(line.stripe), line.total && 'font-semibold')}>
                      {head}
                      {line.cells.map((cell, column) => {
                        const tone = line.tones?.[column]
                        return (
                          <td
                            key={column}
                            className={cn(cls.cell(look, table.columns[column]?.align), 'max-w-[32rem] truncate whitespace-nowrap', tone && TONES[tone])}
                            style={barStyle(table, column, cell, line.total)}
                            title={cell.text}
                          >
                            {cell.text}
                          </td>
                        )
                      })}
                    </tr>
                  )
                }
                if (line.kind === 'group') {
                  return (
                    <tr key={index} className={look.group}>
                      {head}
                      <th colSpan={width} scope="rowgroup" className={cn(cls.group(line.level), 'whitespace-nowrap')} style={{ paddingLeft: cls.groupIndent(line.level) }}>
                        {line.title}
                      </th>
                    </tr>
                  )
                }
                return (
                  <tr key={index} className={cls.totals(line.kind === 'grand')}>
                    {head}
                    <td colSpan={width} className={cn(cls.totalsCell(look), 'text-left whitespace-nowrap')}>
                      <span className="text-slate-500">{line.kind === 'grand' ? 'Total geral' : line.label}</span>
                      {line.totals.map((total) => (
                        <span key={total.key} className={cls.total}>
                          {total.label}: <span className="tabular-nums">{total.cell.text}</span>
                        </span>
                      ))}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {lines.length > limit && (
        <div className="flex items-center justify-between gap-3 border-t border-slate-200 px-3 py-2 text-xs text-slate-500">
          <span>
            Na tela: {limit.toLocaleString('pt-BR')} de {lines.length.toLocaleString('pt-BR')} linhas. O Excel baixado traz todas.
          </span>
          <button
            type="button"
            onClick={() => setLimit((current) => current + GRID_STEP * 3)}
            className="rounded-md px-2 py-1 font-medium text-ink outline-none hover:bg-ink/5 focus-visible:ring-2 focus-visible:ring-brand-500"
          >
            Mostrar mais
          </button>
        </div>
      )}
    </section>
  )
}

/** As folhas A4: mede, pagina e mostra uma folha por vez. */
function SheetView({ report, className, fit = false, lead, tools }: ViewProps) {
  const [top, right, bottom, left] = report.page.margins_mm
  const landscape = report.page.orientation === 'landscape'
  const pageMm = landscape ? { width: A4.height, height: A4.width } : A4
  const pageWidth = pageMm.width * PX_PER_MM
  const pageHeight = pageMm.height * PX_PER_MM
  const contentWidth = (pageMm.width - left - right) * PX_PER_MM
  // Tamanho da letra do relatório (padrão 9): o conteúdo da folha aumenta ou diminui junto, com
  // a mesma largura útil (o texto quebra de novo nela).
  const letter = (report.page.font_size ?? 9) / 9
  const lettered = (extra: CSSProperties = {}): CSSProperties =>
    letter === 1 ? extra : { ...extra, zoom: letter, width: `${100 / letter}%` }

  const { pieces, tables } = useMemo(() => toPieces(report.body), [report])
  const [layout, setLayout] = useState<Layout | null>(null)
  // Mede de novo quando as fontes terminam de carregar (as alturas mudam).
  const [version, setVersion] = useState(0)
  // O bloco sendo medido (do relatório/versão da vez) e as tentativas de esperar as imagens.
  const [cursor, setCursor] = useState<{ report: RenderedReport | null; version: number; at: number; tries: number }>({
    report: null,
    version: 0,
    at: 0,
    tries: 0,
  })
  const session = useRef<Measuring | null>(null)
  const layer = useRef<HTMLDivElement>(null)
  const fresh = layout?.report === report && layout.version === version
  const measuring = !fresh || !layout.done
  const at = cursor.report === report && cursor.version === version ? cursor.at : 0
  const tries = cursor.report === report && cursor.version === version ? cursor.tries : 0
  const end = Math.min(at + CHUNK, pieces.length)
  const { box, room } = useRoom()
  const [realSize, setRealSize] = useState(() => readFlag(REAL_SIZE_KEY))
  // Nunca maior que o real; sempre cabe na largura; com `fit`, a folha inteira cabe na altura.
  const widthZoom = room.width > 0 ? Math.min(1, (room.width - (fit ? ROOM_PAD : 0)) / pageWidth) : 1
  // Na altura, uma folga a mais: reduzida, a letra arredonda para cima e a folha cresce um pouco.
  const heightZoom = room.height > 0 ? (room.height - ROOM_PAD - 12) / pageHeight : 1
  const wholeZoom = Math.max(0.1, Math.min(widthZoom, heightZoom))
  // Só há o que alternar quando a folha inteira fica menor que o tamanho real.
  const canZoom = fit && wholeZoom < widthZoom - 0.01
  const zoom = fit && !(canZoom && realSize) ? wholeZoom : widthZoom
  const toggleSize = () => {
    writeFlag(REAL_SIZE_KEY, !realSize)
    setRealSize(!realSize)
  }

  useEffect(() => {
    if (typeof document === 'undefined' || !document.fonts || document.fonts.status === 'loaded') return
    let alive = true
    void document.fonts.ready.then(() => alive && setVersion((v) => v + 1))
    return () => {
      alive = false
    }
  }, [])

  const chunk = useMemo(() => {
    const indexes: number[] = []
    for (let index = at; index < end; index++) indexes.push(index)
    return indexes
  }, [at, end])

  useLayoutEffect(() => {
    const element = layer.current
    if (!measuring || !element) return
    let state = session.current
    if (!state || state.report !== report || state.version !== version) {
      state = { report, version, paginator: null, heights: [], extra: {}, widths: {}, scales: {} }
      session.current = state
    }
    const fed = state.paginator !== null && state.paginator.next >= end // bloco já medido
    if (!fed) {
      // Espera as imagens deste bloco (até ~5 s) para medir a altura certa delas.
      const expected = pieces.slice(at, end).filter(isImage).length + (at === 0 ? bandImages(report) : 0)
      if (!imagesReady(element, expected) && tries < 50) {
        const timer = setTimeout(() => setCursor({ report, version, at, tries: tries + 1 }), 100)
        return () => clearTimeout(timer)
      }
      if (!state.paginator) {
        const header = height(element.querySelector('[data-band="header"]'))
        const footer = height(element.querySelector('[data-band="footer"]'))
        const available =
          pageHeight - (top + bottom) * PX_PER_MM - (header ? header + GAP : 0) - (footer ? footer + GAP : 0) - 2
        state.paginator = new Paginator(pieces, available)
      }
      // Os trechos de tabela deste bloco, montados direto no DOM (ver `buildFrame`).
      for (const segment of segmentsOf(chunk, pieces)) {
        if (!('table' in segment)) continue
        const first = segment.lines[0]?.index ?? 0
        const slot = element.querySelector(`[data-fast-frame="${first}"]`)
        const table = tables[segment.table]
        if (slot && table && !slot.firstChild) {
          slot.append(buildFrame(table, segment.table, segment.lines, state.widths[segment.table], state.scales[segment.table]))
        }
      }
      // Das tabelas que aparecem pela primeira vez: as larguras das colunas (as folhas usam as
      // mesmas) e, se não cabe na folha, quanto encolher — antes de medir as alturas.
      for (const segment of segmentsOf(chunk, pieces)) {
        if (!('table' in segment) || segment.table in state.widths) continue
        const slot = element.querySelector(`[data-fast-frame="${segment.lines[0]?.index ?? 0}"]`)
        const frame = slot?.firstElementChild as HTMLElement | null | undefined
        const table = tables[segment.table]
        if (!slot || !frame || !table) continue
        const fit = fitTable(frame, contentWidth, letter)
        state.widths[segment.table] = fit.widths
        if (fit.scale >= 1) continue
        state.scales[segment.table] = fit.scale
        // No menor tamanho as larguras mudam: monta de novo com elas (as alturas mudam junto).
        if (fit.scale <= MIN_TABLE_SCALE) slot.replaceChildren(buildFrame(table, segment.table, segment.lines, fit.widths, fit.scale))
        else frame.style.zoom = String(fit.scale)
      }
      // Alturas deste bloco e o que o cabeçalho de cada tabela ocupa.
      for (const node of element.querySelectorAll<HTMLElement>('[data-piece]')) {
        state.heights[Number(node.dataset.piece)] = node.getBoundingClientRect().height
      }
      for (const frame of element.querySelectorAll<HTMLElement>('[data-table]')) {
        const table = Number(frame.dataset.table)
        if (!(table in state.extra)) {
          let rows = 0
          for (const row of frame.querySelectorAll<HTMLElement>('tbody [data-piece]')) rows += state.heights[Number(row.dataset.piece)] ?? 0
          state.extra[table] = Math.max(0, height(frame) - rows)
        }
      }
      state.paginator.feed(end, state.heights, state.extra)
    }
    const done = end >= pieces.length
    if (!fed && state.paginator) {
      setLayout({
        report,
        version,
        pieces,
        tables,
        pages: state.paginator.result(),
        widths: { ...state.widths },
        scales: { ...state.scales },
        done,
      })
    }
    if (done) return
    // O próximo bloco depois que a tela respirar (a folha 1 já aparece).
    const timer = setTimeout(() => setCursor({ report, version, at: end, tries: 0 }), 0)
    return () => clearTimeout(timer)
  }, [measuring, at, end, chunk, tries, report, version, pieces, tables, pageHeight, contentWidth, letter, top, bottom])

  // Uma folha por vez: rodar de novo (relatório novo) volta para a primeira.
  const [sheet, setSheet] = useState<{ report: RenderedReport | null; index: number }>({ report: null, index: 0 })
  const shown = fresh ? layout : null
  const total = shown?.pages.length ?? 1
  const done = shown?.done ?? false
  const current = sheet.report === shown?.report ? Math.min(sheet.index, total - 1) : 0
  const go = useCallback(
    (index: number) => setSheet({ report: shown?.report ?? null, index: Math.max(0, Math.min(index, total - 1)) }),
    [shown, total],
  )
  // Setas do teclado trocam de folha (menos quando se está digitando num campo).
  useEffect(() => {
    if (total < 2) return
    const onKey = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
      const target = event.target as HTMLElement | null
      if (target?.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]')) return
      if (event.key === 'ArrowLeft') go(current - 1)
      else if (event.key === 'ArrowRight') go(current + 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [go, current, total])
  const margins = `${top}mm ${right}mm ${bottom}mm ${left}mm`

  const sheetView = shown && (
    <article aria-label="Relatório" style={{ zoom }}>
      <PageContext.Provider value={{ number: current + 1, total, done }}>
        <section
          aria-label={`Página ${current + 1} de ${total}`}
          className="report-sheet relative isolate flex shrink-0 flex-col rounded-sm border border-slate-200 bg-white text-sm text-ink shadow-md"
          style={{ width: pageWidth, minHeight: pageHeight, padding: margins }}
        >
          {shown.report.page.watermark && <WatermarkLayer mark={shown.report.page.watermark} margins={margins} />}
          <div
            className="flex flex-1 flex-col"
            style={lettered({ minHeight: (pageHeight - (top + bottom) * PX_PER_MM) / letter })}
          >
            {shown.report.header.length > 0 && (
              <div style={{ marginBottom: GAP / letter }}>
                <Band blocks={shown.report.header} where="header" />
              </div>
            )}
            <div className="flex-1">
              <Pieces indexes={shown.pages[current] ?? []} pieces={shown.pieces} tables={shown.tables} widths={shown.widths} scales={shown.scales} />
            </div>
            {shown.report.footer.length > 0 && (
              <div style={{ marginTop: GAP / letter }}>
                <Band blocks={shown.report.footer} where="footer" />
              </div>
            )}
          </div>
        </section>
      </PageContext.Provider>
    </article>
  )
  const pager = (total > 1 || !done) && <Pager current={current} total={total} done={done} go={go} />

  // Trocar de folha em tamanho real volta ao topo dela.
  useEffect(() => {
    if (fit) box.current?.scrollTo?.({ top: 0 })
  }, [fit, box, current])

  const measureLayer = measuring && (
    <div
      ref={layer}
      aria-hidden
      inert
      className="report-sheet pointer-events-none invisible absolute top-0 text-sm text-ink"
      // Fora da tela, à esquerda (não cria rolagem para os lados em tela estreita).
      style={{ width: contentWidth / letter, left: -10_000, ...(letter === 1 ? {} : { zoom: letter }) }}
    >
      {at === 0 && report.header.length > 0 && <Band blocks={report.header} where="header" />}
      {at === 0 && report.footer.length > 0 && <Band blocks={report.footer} where="footer" />}
      <Pieces indexes={chunk} pieces={pieces} tables={tables} fast />
    </div>
  )

  if (fit) {
    const real = canZoom && realSize
    return (
      <div className={cn('relative flex min-h-0 w-full flex-col gap-3', className)}>
        {measureLayer}
        {/* Tela larga: [voltar …] e, no meio, a barra (folhas | exportar · lupa). Mais estreita, a
            barra desce para uma linha própria. */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 xl:grid xl:grid-cols-[minmax(max-content,1fr)_auto_minmax(0,1fr)]">
          <div className="flex flex-wrap items-center gap-2 whitespace-nowrap">{lead}</div>
          <div className="order-last flex w-full justify-center xl:order-none xl:w-auto">
            <div
              role="toolbar"
              aria-label="Relatório pronto"
              className="flex max-w-full flex-wrap items-center justify-center gap-1 rounded-xl border border-slate-200 bg-surface px-2 py-0.5 text-sm text-slate-700"
            >
              {pager}
              {pager && (tools || canZoom) && <span aria-hidden className="mx-1 h-5 w-px bg-slate-200" />}
              {shown && tools}
              {canZoom && (
                <button
                  type="button"
                  onClick={toggleSize}
                  title={realSize ? 'Folha inteira' : 'Tamanho real'}
                  aria-label={realSize ? 'Folha inteira' : 'Tamanho real'}
                  className="rounded-lg p-1.5 text-slate-600 hover:bg-ink/5 hover:text-ink"
                >
                  {realSize ? <ZoomOut aria-hidden className="size-4" /> : <ZoomIn aria-hidden className="size-4" />}
                </button>
              )}
            </div>
          </div>
        </div>
        {/* A folha sobre um fundo neutro; a página nunca rola, só em tamanho real a folha rola
            aqui dentro. */}
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl bg-slate-50">
          <div ref={box} className={cn('min-h-0 flex-1', real ? 'overflow-auto' : 'overflow-hidden')}>
            {shown && <div className="flex min-h-full items-start justify-center p-3">{sheetView}</div>}
          </div>
        </div>
      </div>
    )
  }

  // Prévia do editor: a mesma barra arredondada da tela do relatório pronto, só com as folhas.
  return (
    <div ref={box} className={cn('relative w-full', className)}>
      {measureLayer}
      {shown && (
        <div className="flex flex-col items-center gap-3">
          {pager && (
            <div
              role="toolbar"
              aria-label="Pré-visualização"
              className="flex max-w-full flex-wrap items-center justify-center gap-1 rounded-xl border border-slate-200 bg-surface px-2 py-0.5 text-sm text-slate-700"
            >
              {pager}
            </div>
          )}
          {sheetView}
        </div>
      )}
    </div>
  )
}
