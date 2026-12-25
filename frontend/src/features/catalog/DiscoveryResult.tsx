import { Alert } from '@/components/ui/alert'
import { timeAgo } from '@/lib/time'

import type { Discovery } from './types'

/** Só a falha da última descoberta aparece (explicada); o sucesso não ocupa a tela. */
export function DiscoveryResult({ discovery }: { discovery: Discovery }) {
  if (discovery.status !== 'error') return null
  return (
    <Alert variant="error">
      <p className="font-medium">A última descoberta ({timeAgo(discovery.created_at)}) não deu certo.</p>
      <p>{discovery.error_message}</p>
      {discovery.error_detail && (
        <details className="mt-1 text-xs">
          <summary className="cursor-pointer select-none">Detalhes técnicos (para o TI)</summary>
          <p className="mt-1 font-mono break-words">{discovery.error_detail}</p>
        </details>
      )}
    </Alert>
  )
}
