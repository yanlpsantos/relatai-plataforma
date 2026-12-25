import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowLeft, ArrowUp, Folder, FolderPlus, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { PageHeader } from '@/components/ui/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { plural } from '@/features/catalog/labels'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

import { categoryRemoval, createCategory, removeCategory, renameCategory, reorderCategories } from './api'
import { reportKeys, useCategories } from './hooks'
import type { CategoriesOverview, ReportCategory, Subcategory } from './types'

const errorText = (error: unknown) => (error instanceof ApiError && error.status < 500 ? error.message : authErrorMessage(error))

type Run = (action: () => Promise<CategoriesOverview>, message: string) => Promise<void>

/** Uma categoria ou subcategoria: subir/descer entre as irmãs, renomear e remover. */
function Row({
  item,
  siblings,
  parentId,
  detail,
  question,
  busy,
  run,
  sub = false,
  extra,
  children,
}: {
  item: Subcategory
  siblings: Subcategory[]
  parentId: string | null
  detail: string
  /** A pergunta (“Remover “Documentos”?”); o que acontece com os relatórios vem da API. */
  question: string
  busy: boolean
  run: Run
  sub?: boolean
  extra?: ReactNode
  children?: ReactNode
}) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(item.name)
  const [confirming, setConfirming] = useState(false)
  const index = siblings.findIndex((s) => s.id === item.id)
  const preview = useQuery({
    queryKey: ['reports', 'categories', 'removal', item.id],
    queryFn: () => categoryRemoval(item.id),
    enabled: confirming,
    staleTime: 0,
    gcTime: 0,
  })

  const move = (delta: -1 | 1) => {
    const ids = siblings.map((s) => s.id)
    ids.splice(index, 1)
    ids.splice(index + delta, 0, item.id)
    void run(() => reorderCategories(ids, parentId), 'Ordem do menu atualizada.').catch(() => undefined)
  }

  return (
    <li className={cn('flex flex-col gap-2 py-3', sub ? 'pr-4 pl-12' : 'px-4')}>
      {editing ? (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            void run(() => renameCategory(item.id, name.trim()), `Agora é “${name.trim()}”.`).then(
              () => setEditing(false),
              () => undefined,
            )
          }}
        >
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} aria-label={`Novo nome de “${item.name}”`} className="max-w-sm" autoFocus />
          <Button type="submit" size="sm" disabled={busy}>
            Salvar
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => {
              setName(item.name)
              setEditing(false)
            }}
          >
            Cancelar
          </Button>
        </form>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <Folder aria-hidden className={cn('size-4 shrink-0', sub ? 'text-slate-400' : 'text-slate-500')} />
          <span className="min-w-0 flex-1">
            <span className={cn('block text-ink', !sub && 'font-medium')}>{item.name}</span>
            <span className="block text-xs text-slate-500">{detail}</span>
          </span>
          <div className="flex items-center gap-1" role="group" aria-label={`Ações: ${item.name}`}>
            <Button variant="ghost" size="sm" aria-label={`Subir “${item.name}”`} disabled={busy || index === 0} onClick={() => move(-1)}>
              <ArrowUp aria-hidden className="size-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              aria-label={`Descer “${item.name}”`}
              disabled={busy || index === siblings.length - 1}
              onClick={() => move(1)}
            >
              <ArrowDown aria-hidden className="size-3.5" />
            </Button>
            {extra}
            <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
              <Pencil aria-hidden className="size-3.5" /> Renomear
            </Button>
            <Button variant="ghost" size="sm" className="text-red-700 hover:bg-red-50" onClick={() => setConfirming(true)}>
              <Trash2 aria-hidden className="size-3.5" /> Remover
            </Button>
          </div>
        </div>
      )}
      {confirming && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2 text-sm">
          <span className="px-1 text-slate-700">
            {!preview.data
              ? preview.isError
                ? authErrorMessage(preview.error)
                : 'Conferindo…'
              : (blockedText(item.name, preview.data) ?? `${question} Ela está vazia.`)}
          </span>
          {preview.data && !blockedText(item.name, preview.data) && (
            <Button
              size="sm"
              disabled={busy}
              onClick={() => void run(() => removeCategory(item.id), `“${item.name}” removida.`).catch(() => undefined)}
            >
              Sim, remover
            </Button>
          )}
          <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
            {preview.data && blockedText(item.name, preview.data) ? 'Fechar' : 'Cancelar'}
          </Button>
        </div>
      )}
      {children}
    </li>
  )
}

const reports = (count: number) => (count === 0 ? 'Nenhum relatório' : plural(count, 'relatório', 'relatórios'))

/** Só se remove pasta vazia: antes, os relatórios dela mudam de pasta. */
function blockedText(name: string, { reports: count }: { reports: number }): string | null {
  if (count === 0) return null
  return `“${name}” tem ${plural(count, 'relatório', 'relatórios')}. Mova para outra pasta antes de remover.`
}

/** Categoria com as subcategorias dela logo abaixo (e “+ Subcategoria”). */
function CategoryItem({ category, all, busy, run }: { category: ReportCategory; all: ReportCategory[]; busy: boolean; run: Run }) {
  const [adding, setAdding] = useState(false)
  const [name, setName] = useState('')
  const subs = category.subcategories
  const detail = [
    reports(category.report_count) + (subs.length > 0 ? ' direto nela' : ''),
    ...(subs.length > 0 ? [plural(subs.length, 'subcategoria', 'subcategorias')] : []),
  ].join(' · ')
  const question =
    subs.length > 0
      ? `Remover “${category.name}” e ${subs.length === 1 ? 'a subcategoria' : `as ${subs.length} subcategorias`} dela?`
      : `Remover “${category.name}”?`

  const add = (event: FormEvent) => {
    event.preventDefault()
    const clean = name.trim()
    if (!clean) return
    void run(() => createCategory(clean, category.id), `“${clean}” incluída em “${category.name}”.`).then(
      () => {
        setName('')
        setAdding(false)
      },
      () => undefined,
    )
  }

  return (
    <Row
      item={category}
      siblings={all}
      parentId={null}
      detail={detail}
      question={question}
      busy={busy}
      run={run}
      extra={
        <Button variant="ghost" size="sm" onClick={() => setAdding(true)} aria-label={`Nova subcategoria em “${category.name}”`}>
          <FolderPlus aria-hidden className="size-3.5" /> Subcategoria
        </Button>
      }
    >
      {(subs.length > 0 || adding) && (
        <ul aria-label={`Subcategorias de ${category.name}`} className="-mx-4 -mb-3 divide-y divide-slate-100 border-t border-slate-100 bg-slate-50/60">
          {subs.map((sub) => (
            <Row
              key={sub.id}
              item={sub}
              siblings={subs}
              parentId={category.id}
              detail={reports(sub.report_count)}
              question={`Remover “${sub.name}”?`}
              busy={busy}
              run={run}
              sub
            />
          ))}
          {adding && (
            <li className="py-3 pr-4 pl-12">
              <form onSubmit={add} className="flex flex-wrap items-center gap-2">
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={60}
                  aria-label={`Nome da subcategoria em “${category.name}”`}
                  placeholder="Ex.: Documentos"
                  className="max-w-sm"
                  autoFocus
                />
                <Button type="submit" size="sm" disabled={busy || !name.trim()}>
                  <Plus aria-hidden className="size-3.5" /> Incluir
                </Button>
                <Button type="button" variant="ghost" size="sm" onClick={() => setAdding(false)}>
                  Cancelar
                </Button>
              </form>
            </li>
          )}
        </ul>
      )}
    </Row>
  )
}

/** Organizar as categorias e subcategorias dos relatórios: incluir, renomear, reordenar e remover. */
export function CategoriesPage() {
  const canOrganize = useCan('report:delete')
  const queryClient = useQueryClient()
  const categories = useCategories()
  const [name, setName] = useState('')
  const [notice, setNotice] = useState<string | null>(null)

  const change = useMutation({
    mutationFn: (action: () => Promise<CategoriesOverview>) => action(),
    onSuccess: (overview) => {
      queryClient.setQueryData(reportKeys.categories, overview)
      // O nome da categoria aparece em cada relatório (lista e telas dele).
      void queryClient.invalidateQueries({ queryKey: reportKeys.all, predicate: (q) => q.queryKey[1] !== 'categories' })
    },
  })
  const run: Run = (action, message) => {
    setNotice(null)
    return change.mutateAsync(action).then(() => setNotice(message))
  }

  const back = (
    <Link to="/relatorios" className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-ink">
      <ArrowLeft aria-hidden className="size-4" /> Relatórios
    </Link>
  )
  if (!canOrganize) {
    return (
      <div className="flex flex-col gap-4">
        {back}
        <Alert variant="info">As categorias são organizadas por quem pode excluir relatórios (administração).</Alert>
      </div>
    )
  }

  const list = categories.data?.categories ?? []
  const add = (event: FormEvent) => {
    event.preventDefault()
    const clean = name.trim()
    if (!clean) return
    void run(() => createCategory(clean), `“${clean}” incluída.`).then(() => setName(''), () => undefined)
  }

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title="Categorias de relatórios"
        subtitle="As pastas que aparecem no menu, em “Relatórios”, nesta ordem. Cada categoria pode ter subcategorias (ex.: Colaborador › Documentos); nesse caso, os relatórios ficam nas subcategorias. Só se remove pasta vazia: mova os relatórios dela antes."
      />

      {notice && <Alert variant="success">{notice}</Alert>}
      {change.isError && <Alert variant="error">{errorText(change.error)}</Alert>}

      <form onSubmit={add} className="flex flex-wrap items-end gap-2">
        <label className="flex max-w-sm flex-1 flex-col gap-1.5 text-sm font-medium text-slate-700">
          Nova categoria
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="Ex.: Treinamentos" />
        </label>
        <Button type="submit" disabled={change.isPending || !name.trim()}>
          <Plus aria-hidden className="size-4" /> Incluir
        </Button>
      </form>

      {categories.isPending ? (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Carregando…
        </p>
      ) : categories.isError ? (
        <Alert variant="error">{authErrorMessage(categories.error)}</Alert>
      ) : list.length === 0 ? (
        <p className="text-sm text-slate-600">Nenhuma categoria ainda. Inclua uma para criar relatórios nela.</p>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-slate-100">
            {list.map((category) => (
              <CategoryItem key={category.id} category={category} all={list} busy={change.isPending} run={run} />
            ))}
          </ul>
        </Card>
      )}
    </div>
  )
}
