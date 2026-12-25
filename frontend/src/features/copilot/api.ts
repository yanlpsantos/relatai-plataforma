import { useQuery } from '@tanstack/react-query'

import { ApiError, apiFetch, apiRequest } from '@/lib/api'

type Document = Record<string, unknown>

export interface CopilotStatus {
  available: boolean
  provider: string | null
  model: string | null
  daily_limit: number
}

export type ProposalStatus = 'pending' | 'applied' | 'rejected' | 'undone' | 'expired'

export interface Proposal {
  id: string
  status: ProposalStatus
  summaries: string[]
  /** Versão do relatório em que a pessoa estava (null: rascunho não salvo). */
  base_version: number | null
  /** Versão criada ao aplicar. */
  result_version: number | null
}

/** Resposta com um número (“quantos ativos temos hoje?”): a conta montada pelo Copilot. */
export interface NumberAnswer {
  /** O que o número é (“Colaboradores ativos”). */
  label: string
  /** Como foi contado (“Conta: quantidade de registros de Colaboradores”, os filtros…). */
  summaries: string[]
  /** A conta como relatório: a lista de quem entrou nela e o total. */
  definition: Document
  /** O número, já formatado. Só na resposta do pedido: o número não é guardado. */
  value: string | null
}

export interface CopilotMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  /** Do Copilot: proposal (há mudanças para confirmar), answer (só texto), number ou failed. */
  kind: 'proposal' | 'answer' | 'failed' | 'number' | null
  created_at: string
  proposal: Proposal | null
  number?: NumberAnswer | null
}

export interface Conversation {
  id: string
  report_id: string | null
  messages: CopilotMessage[]
}

export interface Sent {
  question: CopilotMessage
  answer: CopilotMessage
  /** O documento com a proposta aplicada (nada é salvo até “Aplicar”). */
  definition: Document | null
  remaining_today: number | null
}

export interface Decision {
  proposal: Proposal
  /** Versão criada (aplicar ou desfazer num relatório salvo). */
  version: number | null
  /** Aplicar num rascunho: o documento novo. */
  definition: Document | null
}

export const copilotKeys = { status: ['copilot', 'status'] as const }

export const getCopilotStatus = () => apiRequest<CopilotStatus>('/copilot/status')

/** O Copilot está ligado nesta instalação? (Sem IA configurada, a tela não mostra o Copilot.) */
export function useCopilotStatus(enabled = true) {
  return useQuery({ queryKey: copilotKeys.status, queryFn: getCopilotStatus, enabled, staleTime: 5 * 60_000, retry: false })
}

/** A conversa da pessoa sobre o relatório (a mais recente), ou uma nova; sem relatório: rascunho. */
export const openConversation = (reportId: string | null) =>
  apiRequest<Conversation>('/copilot/conversations', { method: 'POST', body: { report_id: reportId } })

type Line =
  | { type: 'step'; text: string }
  | ({ type: 'result' } & Sent)
  | { type: 'error'; status: number; error: { code?: string; message?: string; details?: unknown; request_id?: string | null } }

/**
 * Manda o pedido ao Copilot. Com `onStep`, o servidor avisa linha a linha o que está fazendo
 * (“Procurando “salário” nas tabelas”, “A IA está ocupada; tentando de novo em 5 s”…) e, no fim,
 * manda o resultado.
 */
export async function sendMessage(
  conversationId: string,
  body: { message: string; definition: Document; base_version: number | null },
  onStep?: (text: string) => void,
): Promise<Sent> {
  const response = await apiFetch(`/copilot/conversations/${conversationId}/messages`, {
    method: 'POST',
    body,
    headers: onStep ? { Accept: 'application/x-ndjson' } : {},
  })
  if (!onStep || !response.body || !response.headers.get('Content-Type')?.includes('ndjson')) return (await response.json()) as Sent
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  for (;;) {
    const { value, done } = await reader.read()
    pending += value ?? ''
    const lines = pending.split('\n')
    pending = done ? '' : (lines.pop() ?? '')
    for (const text of lines) {
      if (!text.trim()) continue
      const line = JSON.parse(text) as Line
      if (line.type === 'step') onStep(line.text)
      else if (line.type === 'error') {
        const { code = 'http_error', message = 'Não foi possível falar com o Copilot.', details, request_id } = line.error
        throw new ApiError(line.status, code, message, details, request_id)
      } else return { question: line.question, answer: line.answer, definition: line.definition, remaining_today: line.remaining_today }
    }
    if (done) break
  }
  throw new ApiError(0, 'interrupted', 'A conversa com o Copilot foi interrompida. Tente de novo.')
}

export const decideProposal = (proposalId: string, action: 'apply' | 'reject' | 'undo') =>
  apiRequest<Decision>(`/copilot/proposals/${proposalId}/${action}`, { method: 'POST' })

/** Roda de novo a conta de uma resposta com número (o número não fica guardado). */
export const countAgain = (messageId: string) =>
  apiRequest<{ value: string }>(`/copilot/messages/${messageId}/number`, { method: 'POST' })
