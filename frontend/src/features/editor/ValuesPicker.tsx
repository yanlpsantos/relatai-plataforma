import { Search } from 'lucide-react'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { normalize } from '@/features/catalog/labels'
import { runError } from '@/features/reports/run-error'

import { useColumnValues } from './values'

/** “Escolher da lista”: os valores que existem no banco para o campo do filtro. */
export function ValuesPicker({
  sourceId,
  columnId,
  fieldLabel,
  multiple,
  selected,
  onPick,
  onClose,
}: {
  sourceId: string
  columnId: string
  fieldLabel: string
  multiple: boolean
  selected: (string | number)[]
  onPick: (values: (string | number)[]) => void
  onClose: () => void
}) {
  const values = useColumnValues(sourceId, columnId)
  const [query, setQuery] = useState('')
  const [chosen, setChosen] = useState(() => new Set(selected.map(String)))
  const needle = normalize(query.trim())
  const shown = (values.data?.values ?? []).filter((v) => !needle || normalize(String(v)).includes(needle))

  return (
    <Dialog title={`Valores de “${fieldLabel}”`} description="Os valores que existem hoje no banco de dados." onClose={onClose}>
      {values.isPending ? (
        <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Buscando no banco…
        </p>
      ) : values.isError ? (
        <Alert variant="error">{runError(values.error).message}</Alert>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="relative">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-slate-400" />
            <Input type="search" aria-label="Buscar valor" placeholder="Buscar" value={query} onChange={(e) => setQuery(e.target.value)} className="h-8 pl-8" />
          </div>
          <ul className="max-h-72 overflow-y-auto rounded-md border border-slate-200">
            {shown.map((value) => {
              const text = String(value)
              return (
                <li key={text} className="border-b border-slate-100 last:border-0">
                  {multiple ? (
                    <label className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm hover:bg-slate-50">
                      <input
                        type="checkbox"
                        checked={chosen.has(text)}
                        onChange={(e) => {
                          const next = new Set(chosen)
                          if (e.target.checked) next.add(text)
                          else next.delete(text)
                          setChosen(next)
                        }}
                        className="size-4 accent-brand-700"
                      />
                      {text}
                    </label>
                  ) : (
                    <button type="button" onClick={() => onPick([value])} className="w-full px-3 py-1.5 text-left text-sm hover:bg-brand-50">
                      {text}
                    </button>
                  )}
                </li>
              )
            })}
            {shown.length === 0 && <li className="px-3 py-2 text-sm text-slate-500">Nenhum valor encontrado.</li>}
          </ul>
          {values.data?.truncated && (
            <p className="text-xs text-slate-500">Mostrando os 500 primeiros valores, em ordem. Use a busca ou digite o valor.</p>
          )}
          {multiple && (
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={onClose}>
                Cancelar
              </Button>
              <Button onClick={() => onPick((values.data?.values ?? []).filter((v) => chosen.has(String(v))))}>
                Usar {chosen.size === 1 ? '1 valor' : `${chosen.size} valores`}
              </Button>
            </div>
          )}
        </div>
      )}
    </Dialog>
  )
}
