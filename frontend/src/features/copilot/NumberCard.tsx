import { useMutation } from '@tanstack/react-query'
import { FilePlus2, List, RotateCw, X } from 'lucide-react'
import { useState } from 'react'
import { createPortal } from 'react-dom'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Spinner } from '@/components/ui/spinner'
import { previewReport } from '@/features/reports/api'
import { ReportRunner } from '@/features/reports/ReportRunner'
import { runError } from '@/features/reports/run-error'

import { countAgain, type NumberAnswer } from './api'

type Document = Record<string, unknown>

/**
 * Resposta com um número (“quantos ativos temos hoje?”): o número, como foi contado, a lista de
 * quem entrou na conta e — num relatório ainda vazio — usar a conta como o relatório. O número
 * não fica guardado: numa conversa reaberta, “Mostrar o número” roda a conta de novo.
 */
export function NumberCard({
  messageId,
  number,
  canUse,
  onUse,
}: {
  messageId: string
  number: NumberAnswer
  /** O relatório aberto ainda está vazio: dá para começar por esta conta. */
  canUse: boolean
  onUse: (definition: Document) => void
}) {
  const [value, setValue] = useState(number.value)
  const [listing, setListing] = useState(false)
  const again = useMutation({ mutationFn: () => countAgain(messageId), onSuccess: (result) => setValue(result.value) })

  return (
    <div role="group" aria-label={`Resposta: ${number.label}`} className="w-full rounded-lg border border-slate-200 bg-white p-3">
      <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{number.label}</p>
      {value !== null ? (
        <p className="mt-1 text-3xl font-semibold text-ink tabular-nums">{value}</p>
      ) : (
        <Button size="sm" variant="ghost" className="mt-1" disabled={again.isPending} onClick={() => again.mutate()}>
          {again.isPending ? <Spinner /> : <RotateCw aria-hidden className="size-3.5" />} Mostrar o número
        </Button>
      )}
      {again.isError && (
        <Alert variant="error" className="mt-2">
          {runError(again.error).message}
        </Alert>
      )}
      <details className="mt-2 text-xs text-slate-600">
        <summary className="cursor-pointer select-none">Como contei</summary>
        <ul className="mt-1 flex list-disc flex-col gap-0.5 pl-4">
          {number.summaries.map((summary, index) => (
            <li key={index}>{summary}</li>
          ))}
        </ul>
      </details>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" onClick={() => setListing(true)}>
          <List aria-hidden className="size-3.5" /> Ver a lista
        </Button>
        {canUse && (
          <Button size="sm" variant="ghost" onClick={() => onUse(number.definition)}>
            <FilePlus2 aria-hidden className="size-3.5" /> Usar como relatório
          </Button>
        )}
      </div>
      {listing &&
        // Fora da janela do Copilot (que some quando fecha), por cima de tudo.
        createPortal(
          <Dialog title={number.label} description="Quem entrou na conta, com o total no fim." onClose={() => setListing(false)} size="wide">
            <button
              type="button"
              aria-label="Fechar a lista"
              onClick={() => setListing(false)}
              className="absolute top-4 right-4 flex size-9 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
            >
              <X aria-hidden className="size-5" />
            </button>
            <div className="min-h-0 flex-1 overflow-y-auto bg-slate-50 px-6 py-5">
              <ReportRunner bare questions={[]} run={(input, onProgress, signal) => previewReport(number.definition, input, onProgress, signal)} />
            </div>
          </Dialog>,
          document.body,
        )}
    </div>
  )
}
