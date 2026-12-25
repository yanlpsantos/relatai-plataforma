import { CornerDownLeft, FileText, Search } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router'

import { useAuth } from '@/features/auth/auth-context'
import { useCategories, useReports } from '@/features/reports/hooks'
import { cn } from '@/lib/utils'

import { NAV, visibleSections, withReportCategories, type NavSection } from './navigation'

interface Item {
  key: string
  label: string
  /** Onde fica (“Configurações”, a pasta do relatório…). */
  hint?: string
  to: string
  kind: 'page' | 'report'
}

const MAX_PER_KIND = 8

const plain = (text: string) =>
  text
    .toLowerCase()
    .normalize('NFD')
    .replace(/\p{M}/gu, '')

function pages(sections: NavSection[]): Item[] {
  return sections.flatMap((section) =>
    section.entries.flatMap((entry): Item[] => {
      if (entry.type === 'link') return [{ key: entry.to, label: entry.label, hint: section.label, to: entry.to, kind: 'page' }]
      const own: Item[] = entry.to ? [{ key: entry.to, label: entry.label, hint: section.label, to: entry.to, kind: 'page' }] : []
      const children = entry.children.flatMap((child) => [child, ...(child.children ?? [])])
      return [
        ...own,
        ...children
          .filter((child) => child.to !== entry.to)
          .map((child) => ({ key: child.to, label: child.label, hint: entry.label, to: child.to, kind: 'page' as const })),
      ]
    }),
  )
}

/** Busca rápida (Ctrl K): páginas do menu e relatórios, pelo nome ou pelo código. */
export function CommandPalette({ onClose }: { onClose: () => void }) {
  const auth = useAuth()
  const navigate = useNavigate()
  const listId = useId()
  const input = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const permissions = useMemo(() => (auth.status === 'authenticated' ? auth.user.permissions : []), [auth])
  const canRun = permissions.includes('report:run')
  const categories = useCategories(canRun)
  const reports = useReports(canRun)

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    input.current?.focus()
    return () => previous?.focus?.()
  }, [])

  const items = useMemo(() => {
    const words = plain(query).split(/\s+/).filter(Boolean)
    const matches = (item: Item) => {
      const text = plain(`${item.label} ${item.hint ?? ''}`)
      return words.every((word) => text.includes(word))
    }
    const allPages = pages(visibleSections(withReportCategories(NAV, categories.data), permissions))
    const foundPages = allPages.filter(matches).slice(0, MAX_PER_KIND)
    if (words.length === 0) return foundPages
    const foundReports = (reports.data ?? [])
      .filter((report) => !report.archived_at)
      .map(
        (report): Item => ({
          key: report.id,
          label: `${String(report.code).padStart(3, '0')} · ${report.name}`,
          hint: report.category?.name,
          to: `/relatorios/${report.id}`,
          kind: 'report',
        }),
      )
      .filter(matches)
      .slice(0, MAX_PER_KIND)
    return [...foundReports, ...foundPages]
  }, [query, categories.data, reports.data, permissions])

  const current = Math.min(active, Math.max(items.length - 1, 0))

  function go(item: Item | undefined) {
    if (!item) return
    onClose()
    navigate(item.to)
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault()
      onClose()
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((current + 1) % Math.max(items.length, 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((current - 1 + items.length) % Math.max(items.length, 1))
    } else if (event.key === 'Enter') {
      event.preventDefault()
      go(items[current])
    }
  }

  const optionId = (index: number) => `${listId}-${index}`

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden className="absolute inset-0 bg-black/40 backdrop-blur-[2px]" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Buscar"
        className="relative flex h-[min(28rem,70svh)] w-full max-w-xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl ring-1 ring-ink/5"
      >
        <div className="flex items-center gap-3 border-b border-slate-200 px-4">
          <Search aria-hidden className="size-5 shrink-0 text-slate-500" />
          <input
            ref={input}
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={items.length > 0 ? optionId(current) : undefined}
            aria-label="Buscar relatórios e páginas"
            placeholder="Buscar relatórios e páginas…"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setActive(0)
            }}
            onKeyDown={onKeyDown}
            className="h-14 min-w-0 flex-1 bg-transparent text-base text-ink outline-none placeholder:text-slate-400"
          />
          <kbd className="rounded border border-slate-300 px-1.5 text-[11px] text-slate-500">Esc</kbd>
        </div>
        <ul id={listId} role="listbox" aria-label="Resultados" className="min-h-0 flex-1 overflow-y-auto p-2">
          {items.length === 0 && (
            <li className="px-3 py-8 text-center text-sm text-slate-500">
              {reports.isPending && canRun && query ? 'Buscando…' : 'Nada encontrado.'}
            </li>
          )}
          {items.map((item, index) => (
            <li
              key={item.key}
              id={optionId(index)}
              role="option"
              aria-selected={index === current}
              onMouseMove={() => setActive(index)}
              onClick={() => go(item)}
              className={cn(
                'flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-sm',
                index === current ? 'bg-slate-100 text-ink' : 'text-slate-700',
              )}
            >
              {item.kind === 'report' && <FileText aria-hidden className="size-4 shrink-0 text-slate-500" />}
              <span className="min-w-0 flex-1 truncate">{item.label}</span>
              {item.hint && <span className="shrink-0 truncate text-xs text-slate-500">{item.hint}</span>}
              {index === current && <CornerDownLeft aria-hidden className="size-3.5 shrink-0 text-slate-400" />}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
