import { useState } from 'react'

import { Dialog } from '@/components/ui/dialog'
import type { Column, TableSummary } from '@/features/catalog/types'

import { Calculator } from 'lucide-react'

import type { CalcChoice } from './conditionInfo'
import type { FieldToAdd } from './definition'
import { FieldTree, type TreeContext } from './FieldTree'

/** Escolher um campo (para um filtro): a mesma árvore do painel, sem arrastar. */
export function FieldPicker({
  sourceId,
  rootTable,
  tables,
  title,
  accept,
  calculations = [],
  onPick,
  onPickCalc,
  onClose,
}: {
  sourceId: string
  rootTable: TableSummary
  tables: Map<string, TableSummary>
  title: string
  accept?: (column: Column) => boolean
  /** Os cálculos do relatório, para escolher um deles (filtro pela idade, dias até o aniversário…). */
  calculations?: CalcChoice[]
  onPick: (field: FieldToAdd, column: Column) => void
  onPickCalc?: (choice: CalcChoice) => void
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const ctx: TreeContext = {
    sourceId,
    tables,
    isColumn: () => false,
    onAdd: onPick,
    query,
    actionLabel: (label) => `Escolher “${label}”`,
    draggable: false,
    accept,
  }
  return (
    <Dialog title={title} description="As pastas abrem os dados ligados (departamento, gestor…)." onClose={onClose}>
      <div className="flex h-96 flex-col">
        {onPickCalc && calculations.length > 0 && (
          <div className="mb-2 border-b border-slate-100 pb-2">
            <p className="px-1 pb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Cálculos do relatório</p>
            <ul aria-label="Cálculos do relatório" className="flex flex-col">
              {calculations.map((choice) => (
                <li key={choice.key}>
                  <button
                    type="button"
                    onClick={() => onPickCalc(choice)}
                    aria-label={`Escolher “${choice.label}”`}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-ink outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500"
                  >
                    <Calculator aria-hidden className="size-4 shrink-0 text-brand-700" />
                    <span className="truncate">{choice.label}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <FieldTree rootTable={rootTable} ctx={ctx} onQuery={setQuery} hint={null} />
      </div>
    </Dialog>
  )
}
