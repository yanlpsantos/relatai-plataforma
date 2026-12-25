import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  pointerWithin,
  rectIntersection,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
  type DragStartEvent,
} from '@dnd-kit/core'
import { sortableKeyboardCoordinates } from '@dnd-kit/sortable'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ArrowUpDown, Calculator, Code, Eye, Filter, History, LayoutTemplate, Plus, Save, Table2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { useCan } from '@/features/auth/permissions'
import { useCopilotStatus } from '@/features/copilot/api'
import { CopilotBubble } from '@/features/copilot/CopilotBubble'
import { type Applied } from '@/features/copilot/CopilotPanel'
import { shownName } from '@/features/catalog/labels'
import {
  createReport,
  getReport,
  lookupPreview,
  previewQuestions,
  previewReport,
  renameReport,
  saveReport,
  type SavedReport,
  validateDefinition,
} from '@/features/reports/api'
import { formatCode, parseCode } from '@/features/reports/code'
import { findCategory } from '@/features/reports/categories'
import { reportKeys, useCategories } from '@/features/reports/hooks'
import { ReportRunner } from '@/features/reports/ReportRunner'
import { runError } from '@/features/reports/run-error'
import type { Issue } from '@/features/reports/types'
import { useDataSources } from '@/features/datasources/hooks'
import { readySources } from '@/features/datasources/ready'
import type { DataSource } from '@/features/datasources/types'
import { ImageLibrary } from '@/features/images/ImageLibrary'
import type { LibraryImage } from '@/features/images/api'
import { ApiError } from '@/lib/api'
import { useDebounced } from '@/lib/debounce'
import { useUnsavedChangesWarning } from '@/lib/unsaved-changes'
import { cn } from '@/lib/utils'

import { useTableLookup } from './catalog'
import {
  type Definition,
  type FieldToAdd,
  MAX_COLUMNS,
  addColumn,
  blockingProblem,
  builtOnRoot,
  changeRoot,
  changeSource,
  editableTables,
  isColumn,
  joinWords,
  mainDataset,
  moveColumn,
} from './definition'
import { CalcDialog } from './CalcDialog'
import type { Expr } from './calculations'
import { DesignPage, type PageActions } from './DesignPage'
import { type FilterContext, FiltersDialog } from './FiltersDialog'
import { conditionInfo } from './conditionInfo'
import { type Condition, asFieldType, conditions, filterProblems, rootFilter } from './filters'
import type { Selection } from './selection'
import { FieldTree, type TreeContext } from './FieldTree'
import { hiddenFeatures } from './hidden'
import { type IssueTarget, issueMarks } from './issues'
import { IssuesNotice } from './IssuesNotice'
import { prepareChart } from './charts'
import {
  type Area,
  type BlockRef,
  KIND_LABELS,
  type NewBlockKind,
  getBlock,
  insertBlock,
  moveBlock,
  newBlock,
  removeBlock,
  replaceBlock,
} from './layout'
import { useHistory } from './history'
import { RootPicker } from './RootPicker'
import { SourcePicker } from './SourcePicker'
import { type Meta, PropertiesPanel } from './PropertiesPanel'
import { QueryDialog } from './QueryDialog'
import { SortDialog } from './SortDialog'
import { outputInfo } from './outputs'
import { columnInfo, tablesInUse } from './resolve'
import { addCalculated, addCalculatedColumn, updateCalculated } from './table'
import { ConflictDialog } from './SaveDialogs'

export interface EditorInitial {
  reportId: string | null
  baseVersion: number | null
  meta: Meta
  definition: Definition
  sourceName: string
  /** Pendências no catálogo de agora (o relatório não roda até serem corrigidas). */
  issues: Issue[]
}

type Tab = 'design' | 'preview'

/** Quanto tempo um aviso de sucesso fica à vista. */
const NOTICE_MS = 4000

const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))

/** Arrastar campo: vale onde o ponteiro está (fora da tabela, cancela); pelo teclado, a área. */
const collision: CollisionDetection = (args) => {
  if (args.active.data.current?.kind !== 'field') return closestCenter(args)
  const hits = pointerWithin(args)
  return hits.length > 0 || args.pointerCoordinates ? hits : rectIntersection(args)
}

function PreviewPane({ definition, problems }: { definition: Definition; problems: string[] }) {
  const problem = problems[0] ?? null
  const hasQuestions = definition.data.parameters.length > 0
  const questions = useQuery({
    queryKey: ['preview-questions', JSON.stringify(definition.data.parameters)],
    queryFn: () => previewQuestions(definition as unknown as Record<string, unknown>),
    enabled: !problem && hasQuestions,
    retry: false,
  })
  if (problem) {
    return (
      <Alert variant="warning">
        Antes de pré-visualizar:
        <ul className="mt-1 list-disc pl-5">
          {problems.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </Alert>
    )
  }
  if (hasQuestions && questions.isPending) {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Carregando…
      </p>
    )
  }
  if (questions.isError) {
    const error = runError(questions.error)
    return (
      <Alert variant="error">
        {error.message}
        {error.issues.length > 0 && (
          <ul className="mt-1 list-disc pl-5">
            {error.issues.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        )}
      </Alert>
    )
  }
  return (
    <ReportRunner
      bare
      questions={questions.data?.parameters ?? []}
      run={(input, onProgress, signal) => previewReport(definition as unknown as Record<string, unknown>, input, onProgress, signal)}
      lookup={(key, search, offset) => lookupPreview(definition as unknown as Record<string, unknown>, key, search, offset)}
    />
  )
}

export function Editor({
  initial,
  onCreated,
  onReload,
}: {
  initial: EditorInitial
  /** Relatório criado aqui (primeiro salvamento ou cópia): a rota passa a ser a dele. */
  onCreated: (report: SavedReport) => void
  /** Descartar as mudanças e abrir a versão atual do servidor. */
  onReload: () => void
}) {
  const queryClient = useQueryClient()
  const history = useHistory(initial.definition)
  const definition = history.value
  const [meta, setMeta] = useState(initial.meta)
  const [saved, setSaved] = useState(() => ({ definition: JSON.stringify(initial.definition), meta: initial.meta }))
  const [reportId, setReportId] = useState(initial.reportId)
  const [baseVersion, setBaseVersion] = useState(initial.baseVersion)
  const [selection, setSelection] = useState<Selection>({ kind: 'report' })
  const [tab, setTab] = useState<Tab>('design')
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [sortOpen, setSortOpen] = useState(false)
  // “Query”: o SQL gerado (modo desenvolvedor, só para quem tem `query:debug`).
  const canSeeQuery = useCan('query:debug')
  const [queryOpen, setQueryOpen] = useState(false)
  // Copilot: só quando há IA configurada; a bolinha no canto inferior direito abre a conversa.
  const copilot = useCopilotStatus(useCan('report:create'))
  const [calc, setCalc] = useState<{ key: string | null } | null>(null)
  const [imagePick, setImagePick] = useState<
    { mode: 'insert'; area: Area; after: number | null } | { mode: 'replace'; ref: BlockRef } | null
  >(null)
  const [previewRun, setPreviewRun] = useState(0)
  const [query, setQuery] = useState('')
  const [dragLabel, setDragLabel] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<{ message: string; issues: string[] } | null>(null)
  const [conflict, setConflict] = useState<string | null>(null)
  const [copyError, setCopyError] = useState<string | null>(null)
  const [rootPick, setRootPick] = useState(false)
  const [sourcePick, setSourcePick] = useState(false)

  const dataset = mainDataset(definition)
  const { lookup, index, loading, error: catalogError } = useTableLookup(dataset.source_id, tablesInUse(dataset))
  const root = dataset.root
  const rootTable = root ? index.get(`${root.schema}.${root.table}`) : undefined
  const tablesById = useMemo(() => new Map([...index.values()].map((t) => [t.id, t])), [index])
  const rootDetail = root ? lookup(root) : undefined
  const categories = useCategories()
  const folder = findCategory(categories.data, meta.category_id)
  const folderPath = folder ? (folder.parent ? `${folder.parent.name} › ${folder.category.name}` : folder.category.name) : 'Relatórios'
  const sources = useDataSources()
  const ready = readySources(sources.data)
  const sourceName = sources.data?.find((s) => s.id === dataset.source_id)?.name ?? initial.sourceName
  const rootLabel = rootDetail ? shownName(rootDetail) : rootTable ? shownName(rootTable) : (root?.table ?? '')

  const dirty =
    JSON.stringify(definition) !== saved.definition ||
    meta.code !== saved.meta.code ||
    meta.name !== saved.meta.name ||
    meta.description !== saved.meta.description ||
    meta.category_id !== saved.meta.category_id
  useUnsavedChangesWarning(dirty)

  const namer = (condition: Condition) => {
    const info = conditionInfo(definition, condition, lookup)
    return { label: info.label, type: asFieldType(info.type) }
  }
  const problems = [blockingProblem(definition), ...filterProblems(definition, namer)].filter((p): p is string => Boolean(p))
  const conditionCount = conditions(rootFilter(definition)).length
  const sortCount = dataset.sort?.length ?? 0

  // Conferência contra o catálogo enquanto a pessoa edita (quando ela para de mexer). Com a tabela
  // ainda vazia, quem avisa é o próprio editor ("inclua pelo menos um campo").
  const docText = JSON.stringify(definition)
  const checkedText = useDebounced(docText, 600)
  const building = blockingProblem(definition) !== null
  const validation = useQuery({
    queryKey: ['reports', 'validate', checkedText],
    queryFn: async () => ({ ...(await validateDefinition(JSON.parse(checkedText) as Record<string, unknown>)), doc: checkedText }),
    // Só o documento já assentado: o atrasado ainda pode ser o de antes (ex.: a tabela vazia).
    enabled: !building && checkedText === docText,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
    gcTime: 60_000,
    retry: false,
  })
  const checked = validation.data ?? { errors: initial.issues, warnings: [], doc: saved.definition }
  const errors = building ? [] : checked.errors
  const warnings = building ? [] : checked.warnings
  // As marcas na folha só valem para o documento conferido (posições mudam ao mexer).
  const marks = issueMarks(definition, checked.doc === docText && !building ? checked.errors : [])

  const tables = editableTables(definition)
  const targetTable =
    selection.kind === 'table' || selection.kind === 'column' ? selection.block : (tables[0] ?? null)
  const hidden = hiddenFeatures(definition)

  const change = (next: Definition, group?: string) => {
    history.set(next, group)
    setNotice(null)
  }

  const titlesOf = (block: number) => {
    const table = definition.layout.body[block]
    return table?.type === 'data_table' ? table.columns.map((c) => columnInfo(definition, c, lookup).title) : []
  }

  const add = (field: FieldToAdd, block: number | null = targetTable, at?: number) => {
    if (block === null) return
    const table = definition.layout.body[block]
    if (table?.type === 'data_table' && table.columns.length >= MAX_COLUMNS) {
      setNotice(`A tabela já tem ${MAX_COLUMNS} colunas, o máximo.`)
      return
    }
    change(addColumn(definition, block, field, titlesOf(block), at))
  }

  const filterCtx: FilterContext | null = rootTable
    ? { definition, lookup, sourceId: dataset.source_id, rootTable, tables: tablesById, onChange: change }
    : null

  const calcCtx = rootTable ? { sourceId: dataset.source_id, rootTable, tables: tablesById, lookup, dataset } : null
  const editing = calc?.key ? outputInfo(definition, calc.key, lookup) : null
  // Cálculo que não é de um modelo pronto (ex.: do Copilot): abre como fórmula livre.
  const editingExpr = calc?.key ? ((dataset.calculated ?? []).find((c) => c.key === calc.key)?.expr as Expr | undefined) : undefined

  const calcList = (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <p className="px-1 pb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Cálculos</p>
      <ul className="flex flex-col">
        {(dataset.calculated ?? []).map((item) => {
          const added = targetTable !== null && definition.layout.body[targetTable]?.type === 'data_table' &&
            (definition.layout.body[targetTable] as { columns: { key: string }[] }).columns.some((c) => c.key === item.key)
          return (
            <li key={item.key} className="flex items-center gap-1">
              <button
                type="button"
                title={`${item.label || item.key} = ${outputInfo(definition, item.key, lookup)?.formula ?? ''}`}
                aria-label={`Ver o cálculo “${item.label || item.key}”`}
                // Abre para ver e ajustar (o que não é de um modelo pronto abre como fórmula livre).
                onClick={() => setCalc({ key: item.key })}
                className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-slate-700 outline-none hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500"
              >
                <Calculator aria-hidden className="size-3.5 shrink-0 text-slate-400" />
                <span className="truncate">{item.label || item.key}</span>
              </button>
              {!added && targetTable !== null && (
                <button
                  type="button"
                  aria-label={`Incluir “${item.label || item.key}” na tabela`}
                  onClick={() => change(addCalculatedColumn(definition, targetTable, item.key))}
                  className="flex size-7 shrink-0 items-center justify-center rounded-md text-slate-500 hover:bg-brand-50 hover:text-brand-700"
                >
                  <Plus aria-hidden className="size-4" />
                </button>
              )}
            </li>
          )
        })}
      </ul>
      {targetTable !== null && (
        <Button variant="ghost" size="sm" className="mt-1" onClick={() => setCalc({ key: null })}>
          <Plus aria-hidden className="size-3.5" /> Novo cálculo
        </Button>
      )}
    </div>
  )

  const pickRoot = (next: NonNullable<typeof root>, label: string) => {
    setRootPick(false)
    change(changeRoot(definition, next))
    setSelection({ kind: 'report' })
    setNotice(`Tabela base: “${label}”. Cada linha do relatório é um registro dela.`)
  }

  const pickSource = (source: DataSource) => {
    setSourcePick(false)
    change(changeSource(definition, source.id))
    setSelection({ kind: 'report' })
    setNotice(`Banco de dados: “${source.name}”. Agora escolha a tabela base.`)
  }

  // --- Blocos da folha ---------------------------------------------------------------------
  const pageActions: PageActions = {
    onChange: change,
    onInsert: (area, kind, after, section) => {
      if (kind === 'image') {
        setImagePick({ mode: 'insert', area, after })
        return
      }
      if (kind === 'chart') {
        const prepared = prepareChart(definition)
        if (!prepared) {
          setNotice('O gráfico mostra os totais de cada grupo: agrupe a tabela antes (ex.: por departamento).')
          return
        }
        const inserted = insertBlock(prepared.definition, area, prepared.block, after)
        change(inserted.definition)
        setSelection({ kind: 'block', ref: inserted.ref })
        return
      }
      const inserted = insertBlock(definition, area, newBlock(definition, kind), after, section)
      change(inserted.definition)
      setSelection({ kind: 'block', ref: inserted.ref })
    },
    onMove: (ref, delta) => {
      const moved = moveBlock(definition, ref, delta)
      change(moved.definition)
      setSelection({ kind: 'block', ref: moved.ref })
    },
    onRemove: (ref) => {
      change(removeBlock(definition, ref))
      setSelection({ kind: 'report' })
    },
  }

  const pickImage = (image: LibraryImage) => {
    const target = imagePick
    setImagePick(null)
    if (!target) return
    if (target.mode === 'insert') {
      const block = { type: 'image' as const, image_id: image.id, width_pct: target.area === 'body' ? 50 : 25, align: 'left' as const }
      const inserted = insertBlock(definition, target.area, block, target.after)
      change(inserted.definition)
      setSelection({ kind: 'block', ref: inserted.ref })
    } else {
      const current = getBlock(definition, target.ref)
      if (current?.type === 'image') change(replaceBlock(definition, target.ref, { ...current, image_id: image.id }))
    }
  }

  const tree: TreeContext = {
    sourceId: dataset.source_id,
    tables: tablesById,
    isColumn: (path, column) => targetTable !== null && isColumn(definition, targetTable, path, column),
    onAdd: (field) => add(field),
    query,
  }

  // --- Arrastar -----------------------------------------------------------------------------
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
      keyboardCodes: { start: ['Space'], cancel: ['Escape'], end: ['Space', 'Enter'] },
    }),
  )
  const onDragStart = ({ active }: DragStartEvent) => {
    const data = active.data.current
    setDragLabel(data?.kind === 'field' ? (data.field as FieldToAdd).label : null)
  }
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setDragLabel(null)
    const from = active.data.current
    const to = over?.data.current
    if (!from || !to) return
    const block = to.block as number
    const table = definition.layout.body[block]
    if (table?.type !== 'data_table') return
    const position = to.kind === 'column' ? table.columns.findIndex((c) => c.key === to.key) : table.columns.length
    if (from.kind === 'field') add(from.field as FieldToAdd, block, position)
    else if (from.kind === 'column' && from.block === block) {
      const start = table.columns.findIndex((c) => c.key === from.key)
      change(moveColumn(definition, block, start, Math.min(position, table.columns.length - 1)))
    }
  }

  // --- Pendências ---------------------------------------------------------------------------
  const describe = (target: IssueTarget): string => {
    if (target.kind === 'filters') return 'filtros e perguntas'
    if (target.kind === 'calc') return `cálculo “${outputInfo(definition, target.key, lookup)?.label ?? target.key}”`
    const place = target.selection
    if (place.kind === 'column') {
      const table = definition.layout.body[place.block]
      const column = table?.type === 'data_table' ? table.columns.find((c) => c.key === place.key) : undefined
      return column ? `coluna “${columnInfo(definition, column, lookup).title}”` : 'tabela'
    }
    if (place.kind === 'table') return 'opções da tabela'
    if (place.kind === 'block') {
      const type = getBlock(definition, place.ref)?.type
      return type && type in KIND_LABELS ? KIND_LABELS[type as NewBlockKind].toLowerCase() : 'bloco'
    }
    return 'página'
  }

  const show = (target: IssueTarget) => {
    setTab('design')
    if (target.kind === 'filters') setFiltersOpen(true)
    else if (target.kind === 'calc') setCalc({ key: target.key })
    else {
      setSelection(target.selection)
      // Depois de desenhar a seleção, leva a folha até ela.
      setTimeout(() => document.querySelector('[data-selected]')?.scrollIntoView?.({ block: 'center', behavior: 'smooth' }), 0)
    }
  }

  // --- Salvar -------------------------------------------------------------------------------
  const finishSave = (report: SavedReport, message: string, done: Meta = meta) => {
    // O código volta como a API guardou ("7" → "007").
    const savedMeta = { ...done, code: formatCode(report.code) }
    setMeta(savedMeta)
    queryClient.setQueryData(reportKeys.detail(report.id), report)
    // Todo o resto do relatório em cache fica velho na hora: as perguntas da tela de rodar, as
    // versões, a lista e as pastas. (Sem isso, abrir o relatório logo depois de salvar mostrava as
    // perguntas de antes por até 30 s.) O detalhe acabou de ser gravado acima.
    void queryClient.invalidateQueries({
      queryKey: reportKeys.all,
      predicate: (query) => !(query.queryKey.length === 2 && query.queryKey[1] === report.id),
    })
    setReportId(report.id)
    setBaseVersion(report.current_version)
    setSaved({ definition: JSON.stringify(definition), meta: savedMeta })
    setNotice(message)
  }

  // Salvar é direto: cada salvamento vira uma versão (sem observação).
  const save = async () => {
    if (saving) return
    const name = meta.name.trim()
    const code = parseCode(meta.code)
    if (problems.length > 0 || !name || code === null) {
      setNotice(null)
      setSaveError(
        problems.length > 0
          ? { message: 'Antes de salvar:', issues: problems }
          : !name
            ? { message: 'Dê um nome ao relatório (em “Relatório”, à direita).', issues: [] }
            : { message: 'O relatório está sem código. Crie-o de novo pela pasta (“Novo relatório”).', issues: [] },
      )
      return
    }
    setSaving(true)
    setSaveError(null)
    const body = { definition: definition as unknown as Record<string, unknown>, note: null }
    try {
      if (!reportId || baseVersion === null) {
        const created = await createReport({ ...body, code, name, description: meta.description.trim() || null, category_id: meta.category_id })
        finishSave(created, `“${created.name}” foi salvo.`)
        onCreated(created)
      } else {
        let renamed: { code: number } | null = null
        if (
          meta.code !== saved.meta.code ||
          meta.name !== saved.meta.name ||
          meta.description !== saved.meta.description ||
          meta.category_id !== saved.meta.category_id
        ) {
          renamed = await renameReport(reportId, { code, name, description: meta.description.trim() || null, category_id: meta.category_id })
        }
        const result = await saveReport(reportId, { ...body, base_version: baseVersion })
        const message = result.saved === false ? 'Nada mudou desde a última versão.' : `Versão ${result.current_version} salva.`
        // Mudou de pasta e o código já existia lá: foi com o próximo livre de lá.
        const recoded =
          renamed && renamed.code !== code ? ` Na nova pasta, o código ${formatCode(code)} já existia: agora é ${formatCode(renamed.code)}.` : ''
        finishSave(result, message + recoded)
      }
    } catch (error) {
      if (error instanceof ApiError && error.code === 'version_conflict') {
        setConflict(error.message)
      } else {
        const problem = runError(error)
        setSaveError({ message: problem.message, issues: problem.issues })
      }
    } finally {
      setSaving(false)
    }
  }

  const saveCopy = async (name: string) => {
    setSaving(true)
    setCopyError(null)
    try {
      const created = await createReport({
        name,
        description: meta.description.trim() || null,
        category_id: meta.category_id,
        definition: definition as unknown as Record<string, unknown>,
        note: 'Cópia feita num conflito de edição',
      })
      // A cópia ganha o próximo código livre.
      const copyMeta = { ...meta, name: created.name }
      finishSave(created, `As suas mudanças foram salvas em “${created.name}”.`, copyMeta)
      setConflict(null)
      onCreated(created)
    } catch (error) {
      setCopyError(runError(error).message)
    } finally {
      setSaving(false)
    }
  }

  // --- Copilot ------------------------------------------------------------------------------
  const markSaved = (next: Definition, version: number) => {
    setBaseVersion(version)
    setSaved({ definition: JSON.stringify(next), meta: saved.meta })
    void queryClient.invalidateQueries({ queryKey: reportKeys.all })
  }

  const copilotApplied = ({ definition: next, version }: Applied) => {
    const doc = next as unknown as Definition
    change(doc)
    if (version !== null) {
      markSaved(doc, version)
      setNotice(`Versão ${version} salva com o Copilot.`)
    } else setNotice('Mudanças do Copilot aplicadas. Salve para guardar o relatório.')
  }

  const copilotUndone = async (version: number) => {
    if (!reportId) return
    const detail = await getReport(reportId)
    const doc = detail.definition as unknown as Definition
    change(doc)
    markSaved(doc, detail.current_version)
    setNotice(`Mudança do Copilot desfeita (versão ${version}).`)
  }

  // Avisos de sucesso (versão salva, tabela base trocada…) somem sozinhos depois de 4 s.
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), NOTICE_MS)
    return () => clearTimeout(timer)
  }, [notice])

  // --- Atalhos ------------------------------------------------------------------------------
  // Ctrl+S salva com o documento de agora (a função muda a cada edição).
  const saveRef = useRef(() => {})
  useEffect(() => {
    saveRef.current = () => void save()
  })
  const { undo, redo } = history
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return
      const key = event.key.toLowerCase()
      if (key === 's') {
        event.preventDefault()
        saveRef.current()
        return
      }
      if (isTyping(event.target)) return // nos campos de texto, vale o desfazer do próprio campo
      if (key === 'z' && !event.shiftKey) {
        event.preventDefault()
        undo()
      } else if (key === 'y' || (key === 'z' && event.shiftKey)) {
        event.preventDefault()
        redo()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [undo, redo])

  const status = saving ? 'Salvando…' : !reportId ? 'Ainda não salvo' : dirty ? 'Alterações não salvas' : 'Tudo salvo'

  const tabButton = (value: Tab, label: string, Icon: typeof Eye) => (
    <button
      type="button"
      aria-pressed={tab === value}
      onClick={() => {
        setTab(value)
        if (value === 'preview') setPreviewRun((n) => n + 1)
      }}
      className={cn(
        'inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
        tab === value ? 'bg-white text-ink shadow-xs' : 'text-slate-600 hover:text-ink',
      )}
    >
      <Icon aria-hidden className="size-4" /> {label}
    </button>
  )

  return (
    <div className="flex h-svh flex-col overflow-hidden bg-slate-100 dark:bg-frame">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-slate-200 bg-white px-4">
        <Link
          // Volta para a pasta do relatório (a lista de onde se abre o editor).
          to={saved.meta.category_id ? `/relatorios?categoria=${saved.meta.category_id}` : '/relatorios'}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm text-slate-600 hover:bg-slate-100 hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-4" /> {reportId ? 'Sair do editor' : 'Relatórios'}
        </Link>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold">
            <span className="font-normal text-slate-500">{folderPath} › </span>
            {meta.code && <span className="font-mono text-slate-500">{meta.code.padStart(3, '0')}</span>} {meta.name || 'Relatório sem nome'}
          </p>
          <p role="status" className="text-xs text-slate-500">
            {status}
          </p>
        </div>
        {reportId && (
          <Link
            to={`/relatorios/${reportId}/versoes`}
            className="inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm font-medium text-slate-700 hover:bg-slate-100 hover:text-ink"
          >
            <History aria-hidden className="size-4" /> Histórico
          </Link>
        )}
        {canSeeQuery && (
          <Button
            variant="ghost"
            size="sm"
            aria-haspopup="dialog"
            disabled={!root}
            title={root ? 'O SQL que o relatório gera' : 'Escolha a tabela base primeiro'}
            onClick={() => setQueryOpen(true)}
          >
            <Code aria-hidden className="size-4" /> Query
          </Button>
        )}
        <Button
          variant="ghost"
          size="sm"
          aria-haspopup="dialog"
          disabled={!filterCtx}
          title={root ? undefined : 'Escolha a tabela base primeiro'}
          onClick={() => setFiltersOpen(true)}
        >
          <Filter aria-hidden className="size-4" /> Filtros
          {conditionCount > 0 && (
            <span className="rounded-full bg-primary px-1.5 text-[11px] font-semibold text-on-primary">{conditionCount}</span>
          )}
        </Button>
        <Button
          variant="ghost"
          size="sm"
          aria-haspopup="dialog"
          disabled={!filterCtx}
          title={root ? undefined : 'Escolha a tabela base primeiro'}
          onClick={() => setSortOpen(true)}
        >
          <ArrowUpDown aria-hidden className="size-4" /> Ordenação
          {sortCount > 0 && <span className="rounded-full bg-primary px-1.5 text-[11px] font-semibold text-on-primary">{sortCount}</span>}
        </Button>
        <div role="group" aria-label="Modo" className="inline-flex gap-1 rounded-lg bg-slate-100 p-1">
          {tabButton('design', 'Montar', LayoutTemplate)}
          {tabButton('preview', 'Pré-visualizar', Eye)}
        </div>
        <Button onClick={() => void save()} disabled={saving || (!dirty && Boolean(reportId))}>
          {saving ? <Spinner /> : <Save aria-hidden className="size-4" />} Salvar
        </Button>
      </header>

      <DndContext sensors={sensors} collisionDetection={collision} onDragStart={onDragStart} onDragEnd={onDragEnd} onDragCancel={() => setDragLabel(null)}>
        <div className="grid min-h-0 flex-1 grid-cols-[17rem_minmax(0,1fr)_21rem]">
          <aside aria-label="Campos disponíveis" className="flex min-h-0 flex-col gap-2 border-r border-slate-200 bg-white p-3">
            <h2 className="text-sm font-semibold">Campos</h2>
            {catalogError ? (
              <Alert variant="error">Não foi possível carregar os campos deste banco.</Alert>
            ) : !root ? (
              <div className="flex flex-col items-start gap-2 text-sm text-slate-600">
                <p>Escolha a tabela base para ver os campos. Cada linha do relatório será um registro dela.</p>
                <Button size="sm" onClick={() => setRootPick(true)}>
                  <Table2 aria-hidden className="size-4" /> Escolher tabela base
                </Button>
              </div>
            ) : !rootTable ? (
              loading ? (
                <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
                  <Spinner /> Carregando…
                </p>
              ) : (
                <Alert variant="warning">A tabela principal deste relatório não está mais disponível no catálogo.</Alert>
              )
            ) : (
              <FieldTree rootTable={rootTable} ctx={tree} onQuery={setQuery} footer={calcList} />
            )}
          </aside>

          <main className="relative min-h-0 overflow-auto p-6">
            <div className={cn('mx-auto flex flex-col gap-3', definition.page.output === 'excel' ? 'max-w-none' : 'max-w-[297mm]')}>
              {notice && <Alert variant="success">{notice}</Alert>}
              {saveError && (
                <Alert variant="error">
                  {saveError.message}
                  {saveError.issues.length > 0 && (
                    <ul className="mt-1 list-disc pl-5">
                      {saveError.issues.map((issue, index) => (
                        <li key={index}>{issue}</li>
                      ))}
                    </ul>
                  )}
                </Alert>
              )}
              <IssuesNotice errors={errors} warnings={warnings} definition={definition} describe={describe} onShow={show} />
              {hidden.length > 0 && (
                <Alert variant="info">
                  Ainda não aparecem no editor: {joinWords(hidden)}. Continuam valendo e são mantidos ao salvar.
                </Alert>
              )}
              {tab === 'design' ? (
                <DesignPage
                  definition={definition}
                  lookup={lookup}
                  selection={selection}
                  onSelect={setSelection}
                  actions={pageActions}
                  rootLabel={rootLabel}
                  marks={marks}
                />
              ) : (
                <PreviewPane key={previewRun} definition={definition} problems={problems} />
              )}
            </div>
          </main>

          <aside aria-label="Propriedades" className="relative min-h-0 overflow-y-auto border-l border-slate-200 bg-white p-4">
            <PropertiesPanel
              definition={definition}
              selection={selection}
              lookup={lookup}
              meta={meta}
              sourceId={dataset.source_id}
              sourceName={sourceName}
              onChangeSource={ready.length > 1 ? () => setSourcePick(true) : null}
              rootTable={rootTable}
              rootLabel={rootLabel}
              onChooseRoot={() => setRootPick(true)}
              onChange={change}
              onMeta={setMeta}
              onSelect={setSelection}
              tableCtx={filterCtx}
              onEditCalc={(key) => setCalc({ key })}
              onChangeImage={(ref) => setImagePick({ mode: 'replace', ref })}
            />
          </aside>
        </div>
        <DragOverlay dropAnimation={null}>
          {dragLabel && (
            <span className="inline-flex items-center gap-2 rounded-md border border-brand-300 bg-white px-3 py-1.5 text-sm font-medium shadow-lg">
              {dragLabel}
            </span>
          )}
        </DragOverlay>
      </DndContext>

      {copilot.data?.available && (
        <CopilotBubble
          key={reportId ?? 'rascunho'}
          reportId={reportId}
          baseVersion={baseVersion}
          definition={definition as unknown as Record<string, unknown>}
          dirty={dirty}
          onApplied={copilotApplied}
          onUndone={(version) => void copilotUndone(version)}
        />
      )}
      {queryOpen &&<QueryDialog definition={definition} onClose={() => setQueryOpen(false)} />}
      {sortOpen && filterCtx && <SortDialog ctx={filterCtx} onClose={() => setSortOpen(false)} />}
      {filtersOpen && filterCtx && (
        <FiltersDialog ctx={filterCtx} rootLabel={rootLabel} onClose={() => setFiltersOpen(false)} />
      )}
      {calc && calcCtx && targetTable !== null && (
        <CalcDialog
          ctx={calcCtx}
          editing={calc.key}
          initial={editing && editingExpr ? { label: editing.label, spec: editing.spec ?? { template: 'formula', expr: editingExpr } } : undefined}
          onClose={() => setCalc(null)}
          onSave={(label, build) => {
            change(calc.key ? updateCalculated(definition, calc.key, label, build) : addCalculated(definition, targetTable, label, build))
            setCalc(null)
          }}
        />
      )}
      {rootPick && (
        <RootPicker
          sourceId={dataset.source_id}
          current={root}
          currentLabel={rootLabel}
          confirm={builtOnRoot(definition)}
          onPick={pickRoot}
          onClose={() => setRootPick(false)}
        />
      )}
      {sourcePick && (
        <SourcePicker
          sources={ready}
          currentId={dataset.source_id}
          confirm={root !== null}
          onPick={pickSource}
          onClose={() => setSourcePick(false)}
        />
      )}
      {imagePick && <ImageLibrary onPick={pickImage} onClose={() => setImagePick(null)} />}
      {conflict && (
        <ConflictDialog
          message={conflict}
          name={meta.name}
          busy={saving}
          error={copyError}
          onCopy={(name) => void saveCopy(name)}
          onDiscard={onReload}
          onClose={() => setConflict(null)}
        />
      )}
    </div>
  )
}
