import { CalendarClock, Ellipsis, FileText, Folder, FolderCog, FolderInput, Hash, History, Pencil, Plus, Search, TriangleAlert } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { buttonVariants } from '@/components/ui/button-variants'
import { ROW, TABLE, Td, Th } from '@/components/ui/data-table'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/page'
import { Spinner } from '@/components/ui/spinner'
import { Tag } from '@/components/ui/tag'
import { useMenu } from '@/components/ui/use-menu'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { normalize } from '@/features/catalog/labels'
import { cn } from '@/lib/utils'

import { categoryPath, categoryTint, findCategory, needsSubfolder } from './categories'
import { formatCode } from './code'
import { useCategories, useReports } from './hooks'
import { MoveDialog } from './MoveDialog'
import type { CategoriesOverview, ReportCategory, ReportSummary } from './types'

/** Altura de uma linha padrão da lista (código e nome, sem descrição), em px. */
const ROW_PX = 50

/**
 * Altura da caixa da lista: sempre a de 12 linhas padrão (a mesma em toda pasta, com 1 ou 100
 * relatórios; passando disso, rola por dentro) — e nunca além do fim da tela (a página fica
 * parada; desconta a margem de baixo da página). Nunca menos que `min`.
 */
function useListHeight<T extends HTMLElement>(rows = 12, min = 280) {
  const ref = useRef<T>(null)
  const [height, setHeight] = useState<number | undefined>(undefined)
  useLayoutEffect(() => {
    const measure = () => {
      const element = ref.current
      if (!element) return
      const rect = element.getBoundingClientRect()
      const page = element.closest('main')?.firstElementChild
      // O que fica abaixo da caixa: o espaço de baixo da página (não o vazio de uma pasta com
      // poucos relatórios).
      const below = page ? parseFloat(getComputedStyle(page).paddingBottom) || 0 : 0
      const fill = Math.max(min, Math.floor(window.innerHeight - rect.top - below))
      const next = Math.min(fill, ROW_PX * rows)
      setHeight((current) => (current === next ? current : next))
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  })
  return { ref, height }
}

interface Notice {
  notice?: string
}

/** Avisos do relatório (pasta errada, precisa de ajustes), em etiqueta amarela. */
function Warnings({ misplaced, attention, className }: { misplaced: boolean; attention: boolean; className?: string }) {
  if (!misplaced && !attention) return null
  return (
    <span className={cn('inline-flex flex-wrap gap-1 align-middle', className)}>
      {misplaced && (
        <Tag tint="yellow">
          <FolderInput aria-hidden className="size-3" /> Mover para uma subcategoria
        </Tag>
      )}
      {attention && (
        <Tag tint="yellow">
          <TriangleAlert aria-hidden className="size-3" /> Precisa de ajustes
        </Tag>
      )}
    </span>
  )
}

/** A pasta do relatório como etiqueta pastel (a cor é a da categoria; o caminho inteiro na dica). */
function FolderTag({ report, overview }: { report: ReportSummary; overview: CategoriesOverview | undefined }) {
  if (!report.category) return <span className="text-slate-500">—</span>
  return (
    <Tag tint={categoryTint(overview, report.category)} title={categoryPath(report.category)} className="max-w-full">
      <span className="truncate">{report.category.name}</span>
    </Tag>
  )
}

/** Altura que o menu “⋯” precisa embaixo do botão (senão abre para cima). */
const MENU_ROOM = 170

const ITEM =
  'flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm text-slate-700 outline-none hover:bg-slate-50 focus-visible:bg-slate-100'

/** “⋯” na linha do relatório: Editar, Histórico, Agendar envio e Mover para… (editar e mover, só
 * para quem edita; agendar, para quem monta relatórios). */
function ReportActions({
  report,
  categories,
  onMoved,
}: {
  report: ReportSummary
  categories: CategoriesOverview | undefined
  onMoved: (text: string) => void
}) {
  const { open, setOpen, root } = useMenu()
  const canEdit = useCan('report:edit')
  const canSchedule = useCan('report:create')
  const [moving, setMoving] = useState(false)
  // O menu fica “solto” na tela (posição fixa), para não ser cortado pela lista que rola: abre
  // para baixo do botão ou, sem espaço embaixo, para cima. Rolar a lista fecha o menu.
  const [place, setPlace] = useState<CSSProperties>({})
  const toggle = (button: HTMLButtonElement) => {
    if (open) return setOpen(false)
    const rect = button.getBoundingClientRect()
    const right = window.innerWidth - rect.right
    setPlace(
      window.innerHeight - rect.bottom < MENU_ROOM ? { right, bottom: window.innerHeight - rect.top + 4 } : { right, top: rect.bottom + 4 },
    )
    setOpen(true)
  }
  useEffect(() => {
    if (!open) return
    const close = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [open, root, setOpen])
  return (
    <div ref={root} className="flex justify-end" onClick={(event) => event.stopPropagation()}>
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Ações de “${report.name}”`}
        title="Mais ações"
        onClick={(event) => toggle(event.currentTarget)}
        className="flex size-8 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-ink/5 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <Ellipsis aria-hidden className="size-4" />
      </button>
      {open && (
        <div role="menu" aria-label={`Ações de “${report.name}”`} style={place} className="fixed z-30 w-52 rounded-xl border border-slate-200 bg-white p-1 shadow-lg">
          {canEdit && (
            // O editor é só para computador (a partir de ~1.024 px).
            <Link role="menuitem" to={`/relatorios/${report.id}/editar`} className={cn(ITEM, 'hidden lg:flex')}>
              <Pencil aria-hidden className="size-4 text-slate-500" /> Editar
            </Link>
          )}
          <Link role="menuitem" to={`/relatorios/${report.id}/versoes`} className={ITEM}>
            <History aria-hidden className="size-4 text-slate-500" /> Histórico
          </Link>
          {canSchedule && (
            <Link role="menuitem" to={`/agendamentos/novo?relatorio=${report.id}`} className={ITEM}>
              <CalendarClock aria-hidden className="size-4 text-slate-500" /> Agendar envio
            </Link>
          )}
          {canEdit && categories && (
            <button
              type="button"
              role="menuitem"
              className={ITEM}
              onClick={() => {
                setOpen(false)
                setMoving(true)
              }}
            >
              <FolderInput aria-hidden className="size-4 text-slate-500" /> Mover para…
            </button>
          )}
        </div>
      )}
      {moving && categories && <MoveDialog report={report} categories={categories} onMoved={onMoved} onClose={() => setMoving(false)} />}
    </div>
  )
}

/**
 * A tabela de relatórios no estilo base de dados (ícone em cada coluna, divisórias finas). A linha
 * inteira abre o relatório; o “⋯” no fim tem editar, histórico, agendar e mover.
 */
function ReportTable({
  reports,
  showCategory,
  overview,
  onMoved,
}: {
  reports: ReportSummary[]
  showCategory: boolean
  overview: CategoriesOverview | undefined
  onMoved: (text: string) => void
}) {
  const navigate = useNavigate()
  return (
    <table aria-label="Relatórios" className={cn(TABLE, 'table-fixed')}>
      <thead className="sticky top-0 z-10 bg-surface">
        <tr>
          <Th icon={Hash} className="w-24">
            Código
          </Th>
          <Th icon={FileText}>Nome</Th>
          {showCategory && (
            <Th icon={Folder} className="hidden w-48 md:table-cell">
              Pasta
            </Th>
          )}
          <Th aria-label="Ações" className="w-14 border-l-0" />
        </tr>
      </thead>
      <tbody>
        {reports.map((report) => (
          <tr key={report.id} onClick={() => navigate(`/relatorios/${report.id}`)} className={cn(ROW, 'cursor-pointer')}>
            <Td className="font-mono text-[0.8125rem] text-slate-500">{formatCode(report.code)}</Td>
            <Td>
              {/* O link leva o nome (teclado e leitores de tela); o clique na linha faz o mesmo. */}
              <Link
                to={`/relatorios/${report.id}`}
                onClick={(event) => event.stopPropagation()}
                className="font-medium text-slate-950 outline-none hover:underline hover:decoration-slate-300 hover:underline-offset-4 focus-visible:underline"
              >
                {report.name}
              </Link>
              <Warnings misplaced={needsSubfolder(overview, report.category)} attention={report.needs_attention} className="ml-2" />
              {report.description && <span className="mt-0.5 block truncate text-[0.8125rem] text-slate-500">{report.description}</span>}
            </Td>
            {showCategory && (
              <Td className="hidden md:table-cell">
                <FolderTag report={report} overview={overview} />
              </Td>
            )}
            <Td className="border-l-0 py-1 pr-2">
              <ReportActions report={report} categories={overview} onMoved={onMoved} />
            </Td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function ReportsPage() {
  const location = useLocation()
  const { notice } = (location.state ?? {}) as Notice
  const canDelete = useCan('report:delete')
  const canCreate = useCan('report:create')
  const [query, setQuery] = useState('')
  const [moved, setMoved] = useState<string | null>(null)
  const reports = useReports()
  const { ref: listRef, height: listHeight } = useListHeight<HTMLDivElement>()
  const categories = useCategories()

  // `?categoria=<id>` (vindo do menu): só os relatórios dela.
  const [params] = useSearchParams()
  const chosen = params.get('categoria')
  const found = findCategory(categories.data, chosen)
  const category = found?.category
  const title = category?.name ?? 'Relatórios'
  const unknownCategory = Boolean(chosen && categories.data && !category)
  // Categoria com subcategorias não tem tela (no menu, ela só abre e fecha): volta a todos.
  const hasSubfolders = Boolean(found && !found.parent && (found.category as ReportCategory).subcategories.length > 0)
  // Numa categoria: também os das subcategorias dela.
  const inChosen = (r: ReportSummary) => r.category?.id === chosen || r.category?.parent?.id === chosen

  const inFolder = (reports.data ?? []).filter((r) => !chosen || inChosen(r))
  const needle = normalize(query.trim())
  const visible = inFolder.filter(
    (r) => !needle || normalize(`${formatCode(r.code)} ${r.name} ${r.description ?? ''}`).includes(needle),
  )
  // Todo relatório novo nasce numa pasta: “Novo relatório” só dentro de uma.
  const newReport = category ? `/relatorios/novo?categoria=${category.id}` : null

  if (hasSubfolders) return <Navigate to="/relatorios" replace />

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title={title}
        subtitle={reports.data ? (inFolder.length === 1 ? '1 relatório' : `${inFolder.length} relatórios`) : undefined}
        actions={
          <>
            {canDelete && (
              <Link to="/relatorios/categorias" className={buttonVariants({ variant: 'secondary' })}>
                <FolderCog aria-hidden className="size-4" /> Organizar categorias
              </Link>
            )}
            {canCreate && newReport && (
              // O editor é só para computador (a partir de ~1.024 px).
              <Link to={newReport} className={cn(buttonVariants(), 'hidden lg:inline-flex')}>
                <Plus aria-hidden className="size-4" /> Novo relatório
              </Link>
            )}
          </>
        }
      />

      {(unknownCategory || notice || moved) && (
        <div className="-mt-4 flex flex-col gap-3">
          {unknownCategory && (
            <Alert variant="warning">
              Esta categoria não existe mais. <Link to="/relatorios" className="font-medium underline">Ver todos os relatórios</Link>
            </Alert>
          )}
          {notice && <Alert variant="success">{notice}</Alert>}
          {moved && <Alert variant="success">{moved}</Alert>}
        </div>
      )}

      <div className="flex flex-col">
        <div className="flex flex-wrap items-center justify-end gap-3 border-b border-slate-200 pb-3">
          <div className="relative w-full sm:w-72">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-slate-500" />
            <Input
              type="search"
              aria-label="Buscar relatório"
              placeholder="Filtrar…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="h-8 pl-8"
            />
          </div>
        </div>

        {reports.isPending ? (
          <div role="status" className="flex items-center gap-2 py-6 text-sm text-slate-500">
            <Spinner /> Carregando…
          </div>
        ) : reports.isError ? (
          <div className="pt-4">
            <Alert variant="error">{authErrorMessage(reports.error)}</Alert>
          </div>
        ) : reports.data.length === 0 || (visible.length === 0 && !needle) ? (
          <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
            <span className="flex size-11 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-ink">
              <FileText aria-hidden className="size-5" />
            </span>
            <h2 className="mt-2 text-base font-semibold text-slate-950">
              {chosen ? `Nenhum relatório em “${title}” ainda` : 'Nenhum relatório ainda'}
            </h2>
            <p className="max-w-md text-sm text-slate-500">
              {chosen && canCreate && newReport
                ? 'Clique em “Novo relatório” para criar o primeiro desta pasta (num computador).'
                : chosen
                  ? 'Os relatórios desta pasta aparecem aqui.'
                  : 'Os relatórios criados na sua organização aparecem aqui, nas pastas.'}
            </p>
          </div>
        ) : (
          // Caixa de tamanho fixo que rola por dentro (a página fica parada).
          <div ref={listRef} className="overflow-y-auto overscroll-contain" style={{ height: listHeight }}>
            {visible.length === 0 ? (
              <p className="px-3 py-10 text-center text-sm text-slate-500">Nenhum relatório encontrado para “{query}”.</p>
            ) : (
              <ReportTable reports={visible} showCategory={!chosen} overview={categories.data} onMoved={setMoved} />
            )}
          </div>
        )}
      </div>
    </div>
  )
}
