import { CircleAlert, CircleCheck } from 'lucide-react'

import { ReadOnlyHint } from './ReadOnlyHint'
import type { ConnectionTest } from './types'

export function TestResultPanel({ result }: { result: ConnectionTest }) {
  if (result.ok) {
    return (
      <div role="status" className="flex flex-col gap-2 rounded-xl bg-tag-green-bg p-4 text-tag-green">
        <p className="flex items-center gap-2 text-sm font-medium">
          <CircleCheck aria-hidden className="size-4" /> Conexão funcionando!
        </p>
        <p className="text-xs opacity-90">
          {[result.server_version, result.latency_ms !== null ? `respondeu em ${result.latency_ms} ms` : null]
            .filter(Boolean)
            .join(' · ')}
        </p>
        <ReadOnlyHint readOnly={result.read_only} />
      </div>
    )
  }
  return (
    <div role="alert" className="flex flex-col gap-2 rounded-xl bg-tag-red-bg p-4 text-tag-red">
      <p className="flex items-start gap-2 text-sm font-medium">
        <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" /> {result.message}
      </p>
      {result.detail && (
        <details className="text-xs opacity-90">
          <summary className="cursor-pointer select-none">Detalhes técnicos (para o TI)</summary>
          <p className="mt-1 font-mono break-words">{result.detail}</p>
        </details>
      )}
    </div>
  )
}
