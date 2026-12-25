import { Database } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import type { DataSource } from '@/features/datasources/types'
import { cn } from '@/lib/utils'

/** Trocar o banco de dados do relatório (só aparece com mais de um banco pronto). */
export function SourcePicker({
  sources,
  currentId,
  confirm,
  onPick,
  onClose,
}: {
  sources: DataSource[]
  currentId: string
  /** Já há tabela base escolhida (e o que foi montado a partir dela): trocar pede confirmação. */
  confirm: boolean
  onPick: (source: DataSource) => void
  onClose: () => void
}) {
  const [pending, setPending] = useState<DataSource | null>(null)

  if (pending) {
    return (
      <Dialog title={`Trocar o banco de dados para “${pending.name}”?`} onClose={() => setPending(null)}>
        <p className="text-sm text-slate-700">
          As tabelas são outras: a tabela base volta a ficar por escolher e colunas, cálculos, filtros, agrupamentos,
          totais e os valores de campos nos textos serão removidos. Títulos, textos, perguntas e imagens ficam. Dá para
          desfazer com Ctrl+Z.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPending(null)}>
            Cancelar
          </Button>
          <Button onClick={() => onPick(pending)}>Trocar o banco de dados</Button>
        </div>
      </Dialog>
    )
  }

  return (
    <Dialog title="Banco de dados" description="De onde vêm os dados do relatório." onClose={onClose}>
      <ul aria-label="Bancos de dados" className="flex flex-col gap-1">
        {sources.map((source) => {
          const selected = source.id === currentId
          return (
            <li key={source.id}>
              <button
                type="button"
                aria-current={selected || undefined}
                onClick={() => (selected ? onClose() : confirm ? setPending(source) : onPick(source))}
                className={cn(
                  'flex w-full items-start gap-3 rounded-lg border px-3 py-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
                  selected ? 'border-brand-500 bg-brand-50' : 'border-slate-200 hover:bg-slate-50',
                )}
              >
                <Database aria-hidden className={cn('mt-0.5 size-4 shrink-0', selected ? 'text-brand-700' : 'text-slate-500')} />
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-ink">{source.name}</span>
                  <span className="block text-xs text-slate-600">
                    {source.kind_label} · {source.database}
                  </span>
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </Dialog>
  )
}
