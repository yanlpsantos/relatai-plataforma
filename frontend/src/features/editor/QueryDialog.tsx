import { useQuery } from '@tanstack/react-query'
import { Check, Copy, X } from 'lucide-react'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Dialog } from '@/components/ui/dialog'
import { Spinner } from '@/components/ui/spinner'
import { generatedSql } from '@/features/reports/api'
import { runError } from '@/features/reports/run-error'

import type { Definition } from './definition'

const KIND_LABELS: Record<string, string> = {
  detail: 'Registros',
  report_totals: 'Totais do relatório',
}

function kindLabel(kind: string): string {
  const level = /^group_totals_(\d+)$/.exec(kind)
  return level ? `Subtotais (nível ${level[1]})` : (KIND_LABELS[kind] ?? kind)
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      aria-label="Copiar SQL"
      title="Copiar SQL"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        })
      }}
      className="absolute top-2 right-2 flex size-7 items-center justify-center rounded-md text-slate-400 hover:bg-slate-700 hover:text-white"
    >
      {copied ? <Check aria-hidden className="size-3.5" /> : <Copy aria-hidden className="size-3.5" />}
    </button>
  )
}

/** “Query”: o SQL que o relatório gera em cada banco, do jeito que está agora (não executa nada). */
export function QueryDialog({ definition, onClose }: { definition: Definition; onClose: () => void }) {
  const sql = useQuery({
    queryKey: ['generated-sql', JSON.stringify(definition)],
    queryFn: () => generatedSql(definition as unknown as Record<string, unknown>),
    retry: false,
    staleTime: 0,
  })

  return (
    <Dialog title="Query" onClose={onClose} size="wide">
      <button
        type="button"
        aria-label="Fechar query"
        onClick={onClose}
        className="absolute top-4 right-4 flex size-9 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <X aria-hidden className="size-5" />
      </button>
      <div className="min-h-0 flex-1 overflow-y-auto bg-slate-50 px-6 py-5">
        {sql.isPending ? (
          <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner /> Gerando o SQL…
          </p>
        ) : sql.isError ? (
          <Alert variant="error">
            {runError(sql.error).message}
            {runError(sql.error).issues.length > 0 && (
              <ul className="mt-1 list-disc pl-5">
                {runError(sql.error).issues.map((issue, index) => (
                  <li key={index}>{issue}</li>
                ))}
              </ul>
            )}
          </Alert>
        ) : (
          <div className="flex flex-col gap-6">
            {sql.data.map((dataset) => (
              <section key={dataset.dataset} className="flex flex-col gap-3" aria-label={`Consultas de ${dataset.dataset}`}>
                <p className="text-sm text-slate-500">
                  {dataset.data_source} · {dataset.dialect}
                </p>
                {dataset.queries.map((query) => (
                  <div key={query.kind} className="flex flex-col gap-2">
                    <h3 className="text-sm font-medium text-ink">{kindLabel(query.kind)}</h3>
                    <div className="relative">
                      <pre className="rounded-lg bg-slate-900 p-4 pr-12 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap text-slate-100">{query.sql}</pre>
                      <CopyButton text={query.sql} />
                    </div>
                    {query.params.length > 0 && (
                      <table className="w-fit text-xs">
                        <tbody className="font-mono">
                          {query.params.map((param) => (
                            <tr key={param.name}>
                              <td className="pr-4 text-slate-500">{param.name}</td>
                              <td className="break-all text-slate-800">
                                {param.value === null ? <span className="font-sans text-slate-400">informado na tela de entrada</span> : JSON.stringify(param.value)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                ))}
              </section>
            ))}
          </div>
        )}
      </div>
    </Dialog>
  )
}
