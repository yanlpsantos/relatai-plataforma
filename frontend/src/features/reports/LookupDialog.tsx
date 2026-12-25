import { useInfiniteQuery } from '@tanstack/react-query'
import { Check, Search, X } from 'lucide-react'
import { useState } from 'react'
import { createPortal } from 'react-dom'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { useDebounced } from '@/lib/debounce'
import { cn } from '@/lib/utils'

import { runError } from './run-error'
import type { Lookup, Question } from './types'

/**
 * A lupa: os registros do banco para o campo da pergunta, 50 por vez (“Mostrar mais”), com busca
 * pelo valor ou pelo nome. Numa pergunta de vários valores, marca quantos quiser; numa de um valor,
 * escolhe um. Os já informados no campo começam marcados.
 */
export function LookupDialog({
  question,
  lookup,
  selected: initial,
  onConfirm,
  onClose,
}: {
  question: Question
  lookup: Lookup
  /** Os valores que já estão no campo (texto, como a tela mostra). */
  selected: string[]
  onConfirm: (values: string[]) => void
  onClose: () => void
}) {
  const [search, setSearch] = useState('')
  const settled = useDebounced(search.trim(), 300)
  const [selected, setSelected] = useState<string[]>(initial)
  const many = question.multiple

  const pages = useInfiniteQuery({
    queryKey: ['lookup', question.key, settled],
    queryFn: ({ pageParam }) => lookup(question.key, settled, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, all) => (last.has_more ? all.reduce((n, page) => n + page.items.length, 0) : undefined),
    staleTime: 60_000,
    retry: false,
  })
  const first = pages.data?.pages[0]
  const items = pages.data?.pages.flatMap((page) => page.items) ?? []

  const toggle = (value: string) => {
    if (!many) {
      setSelected([value])
      return
    }
    setSelected((current) => (current.includes(value) ? current.filter((v) => v !== value) : [...current, value]))
  }
  const count = selected.length

  return createPortal(
    <Dialog
      title={`Escolher ${question.label}`}
      onClose={onClose}
      size="lg"
    >
      <button
        type="button"
        aria-label="Fechar"
        onClick={onClose}
        className="absolute top-4 right-4 flex size-8 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <X aria-hidden className="size-4" />
      </button>
      <div className="relative">
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-slate-500" />
        <Input
          type="search"
          aria-label="Pesquisar"
          placeholder={first?.label_title ? `Pesquisar por ${first.value_title.toLowerCase()} ou ${first.label_title.toLowerCase()}…` : 'Pesquisar…'}
          value={search}
          maxLength={100}
          onChange={(e) => setSearch(e.target.value)}
          className="pl-8"
        />
      </div>

      {/* Altura fixa: a janela não muda de tamanho com o que a busca acha. */}
      <div className="-mx-1 overflow-y-auto overscroll-contain px-1" style={{ height: 'min(24rem, 50svh)' }}>
        {pages.isPending ? (
          <p role="status" className="flex items-center gap-2 py-6 text-sm text-slate-500">
            <Spinner /> Buscando no banco…
          </p>
        ) : pages.isError ? (
          <Alert variant="error">{runError(pages.error).message}</Alert>
        ) : items.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-500">{settled ? `Nada encontrado para “${settled}”.` : 'Nenhum registro no banco.'}</p>
        ) : (
          <>
          <div aria-hidden className="sticky top-0 z-10 flex items-center gap-3 border-b border-slate-200 bg-surface px-2 py-1.5 text-xs font-medium text-slate-500">
            <span className="size-4 shrink-0" />
            <span className="w-24 shrink-0">{first?.value_title}</span>
            {first?.label_title && <span className="min-w-0 truncate">{first.label_title}</span>}
          </div>
          <ul role="listbox" aria-label={question.label} aria-multiselectable={many} className="flex flex-col">
            {items.map((item, index) => {
              const value = String(item.value)
              const on = selected.includes(value)
              return (
                <li key={`${value}-${index}`} role="presentation">
                  <button
                    type="button"
                    role="option"
                    aria-selected={on}
                    onClick={() => toggle(value)}
                    className={cn(
                      'flex w-full items-center gap-3 rounded-md px-2 py-1.5 text-left text-sm outline-none hover:bg-ink/[0.04] focus-visible:ring-2 focus-visible:ring-brand-500',
                      on && 'bg-selected',
                    )}
                  >
                    <span
                      aria-hidden
                      className={cn(
                        'flex size-4 shrink-0 items-center justify-center border',
                        many ? 'rounded' : 'rounded-full',
                        on ? 'border-brand-700 bg-brand-700 text-white' : 'border-slate-300 bg-surface',
                      )}
                    >
                      {on && <Check className="size-3" strokeWidth={3} />}
                    </span>
                    <span className="w-24 shrink-0 font-mono text-slate-700 tabular-nums">{value}</span>
                    {item.label && <span className="min-w-0 truncate text-ink">{item.label}</span>}
                  </button>
                </li>
              )
            })}
          </ul>
          </>
        )}
        {pages.hasNextPage && (
          <div className="py-2">
            <Button variant="ghost" size="sm" disabled={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
              {pages.isFetchingNextPage && <Spinner />} Mostrar mais
            </Button>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
        <p className="text-sm text-slate-600" aria-live="polite">
          {count === 0 ? 'Nenhum selecionado' : count === 1 ? '1 selecionado' : `${count} selecionados`}
          {many && count > 0 && (
            <button type="button" onClick={() => setSelected([])} className="ml-2 text-brand-700 underline-offset-2 hover:underline">
              Limpar
            </button>
          )}
        </p>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button onClick={() => onConfirm(selected)} disabled={!many && count === 0}>
            {many ? 'Usar os selecionados' : 'Usar este'}
          </Button>
        </div>
      </div>
    </Dialog>,
    document.body,
  )
}
