import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Check, Undo2, X } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { runError } from '@/features/reports/run-error'
import { cn } from '@/lib/utils'

import { type Conversation, type CopilotMessage, type Proposal, decideProposal, openConversation, sendMessage } from './api'
import { AiMark } from './AiMark'
import { NumberCard } from './NumberCard'

type Document = Record<string, unknown>

const conversationKey = (reportId: string | null) => ['copilot', 'conversation', reportId ?? 'rascunho'] as const

/** Sugestões da conversa vazia: tocar coloca o texto na caixa (dá para ajustar antes de enviar). */
const SUGGESTIONS = [
  'Inclua o departamento e o salário',
  'Mostre só os ativos',
  'Agrupe por departamento com o total de salários',
  'Quantos ativos temos hoje?',
]

/** Relatório ainda sem campos nem cálculos: uma conta do Copilot pode virar o relatório. */
function isEmpty(definition: Document): boolean {
  const data = definition.data as { datasets?: { fields?: unknown[]; calculated?: unknown[] }[] } | undefined
  const dataset = data?.datasets?.[0]
  return !dataset?.fields?.length && !dataset?.calculated?.length
}

export interface Applied {
  definition: Document
  /** Versão salva pelo Copilot (relatório salvo) ou null (rascunho: falta salvar). */
  version: number | null
}

/**
 * Painel do Copilot no editor: a conversa sobre o relatório e as propostas (“O Copilot quer
 * fazer…”) com Aplicar / Recusar / Desfazer. Nada muda sem a pessoa confirmar. A IA só vê os nomes
 * do catálogo e o resumo do relatório — nunca os registros.
 */
export function CopilotPanel({
  reportId,
  baseVersion,
  definition,
  dirty,
  onApplied,
  onUndone,
  onClose,
  onBusy,
}: {
  reportId: string | null
  baseVersion: number | null
  definition: Document
  /** Há alterações não salvas no editor. */
  dirty: boolean
  onApplied: (applied: Applied) => void
  /** Desfeito num relatório salvo: a versão nova (igual à de antes da proposta). */
  onUndone: (version: number) => void
  onClose: () => void
  /** A IA começou ou terminou de trabalhar num pedido. */
  onBusy?: (busy: boolean) => void
}) {
  const queryClient = useQueryClient()
  const key = conversationKey(reportId)
  const conversation = useQuery({ queryKey: key, queryFn: () => openConversation(reportId), staleTime: Infinity, retry: false })
  const docText = JSON.stringify(definition)
  // O documento de quando cada proposta foi pedida: mexeu depois, a proposta não serve mais.
  const [askedDocs, setAskedDocs] = useState<Record<string, string>>({})
  const [text, setText] = useState('')
  const [remaining, setRemaining] = useState<number | null>(null)
  const listEnd = useRef<HTMLDivElement>(null)

  const update = (change: (current: Conversation) => Conversation) =>
    queryClient.setQueryData<Conversation>(key, (current) => (current ? change(current) : current))

  // O que o Copilot está fazendo agora, contado pelo servidor (troca no mesmo lugar).
  const [step, setStep] = useState<string | null>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const send = useMutation({
    mutationFn: (message: string) => {
      if (!conversation.data) throw new Error('Conversa ainda não carregou')
      setStep(null)
      return sendMessage(conversation.data.id, { message, definition, base_version: reportId ? baseVersion : null }, setStep)
    },
    // Não foi: o pedido volta para a caixa, para tentar de novo sem redigitar.
    onError: (_error, message) => setText((current) => current || message),
    onSuccess: (sent) => {
      const proposal = sent.answer.proposal
      if (proposal) setAskedDocs((current) => ({ ...current, [proposal.id]: docText }))
      setRemaining(sent.remaining_today)
      update((current) => ({
        ...current,
        // A proposta nova vence as pendentes.
        messages: [
          ...current.messages.map((m) => (m.proposal?.status === 'pending' ? { ...m, proposal: { ...m.proposal, status: 'expired' as const } } : m)),
          sent.question,
          sent.answer,
        ],
      }))
    },
  })

  const decide = useMutation({
    mutationFn: ({ proposal, action }: { proposal: Proposal; action: 'apply' | 'reject' | 'undo' }) => decideProposal(proposal.id, action),
    onSuccess: (decision, { action }) => {
      update((current) => ({
        ...current,
        messages: current.messages.map((m) => (m.proposal?.id === decision.proposal.id ? { ...m, proposal: decision.proposal } : m)),
      }))
      if (action === 'apply' && decision.definition) onApplied({ definition: decision.definition, version: decision.version })
      if (action === 'undo' && decision.version !== null) onUndone(decision.version)
    },
    // A proposta pode ter expirado (conflito, outra mais nova): a conversa mostra como ficou.
    onError: () => void queryClient.invalidateQueries({ queryKey: key }),
  })

  useEffect(() => {
    onBusy?.(send.isPending)
  }, [send.isPending, onBusy])

  const count = conversation.data?.messages.length ?? 0
  useEffect(() => {
    listEnd.current?.scrollIntoView?.({ block: 'end' })
  }, [count, send.isPending])
  // A caixa fica bloqueada enquanto o Copilot trabalha; quando termina, volta o cursor para ela.
  const wasPending = useRef(false)
  useEffect(() => {
    if (wasPending.current && !send.isPending) input.current?.focus()
    wasPending.current = send.isPending
  }, [send.isPending])

  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    const message = text.trim()
    if (!message || send.isPending || !conversation.data) return
    // A mensagem sai da caixa na hora (aparece na conversa).
    setText('')
    send.mutate(message)
  }
  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  const stale = (proposal: Proposal) => {
    const asked = askedDocs[proposal.id]
    if (asked !== undefined) return asked !== docText
    // Proposta de antes (a conversa foi reaberta): só vale sobre o relatório como está salvo.
    return dirty || (reportId !== null && proposal.base_version !== baseVersion)
  }

  return (
    <section aria-label="Conversa com o Copilot" className="flex h-full min-h-0 flex-col">
      <header className="flex items-center gap-2.5 px-4 pt-4 pb-3">
        <AiMark className="size-5" />
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold tracking-tight">Copilot</h2>
          <p className="text-xs text-slate-500">Nada muda sem você confirmar.</p>
        </div>
        <button
          type="button"
          aria-label="Fechar o Copilot"
          onClick={onClose}
          className="rounded-full p-1.5 text-slate-500 outline-none hover:bg-ink/5 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          <X aria-hidden className="size-4" />
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-2" aria-live="polite">
        {conversation.isPending ? (
          <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
            <AiMark thinking className="size-4" /> Carregando…
          </p>
        ) : conversation.isError ? (
          <Alert variant="error">{runError(conversation.error).message}</Alert>
        ) : (
          <ol className="flex flex-col gap-3">
            {conversation.data.messages.length === 0 && !send.isPending && (
              <li className="flex flex-col items-center gap-4 pt-10 pb-2 text-center">
                <AiMark className="size-9" />
                <div>
                  <p className="text-base font-semibold tracking-tight text-ink">Como posso ajudar?</p>
                  <p className="mt-1 text-sm text-slate-500">Peça mudanças no relatório ou pergunte um número.</p>
                </div>
                <ul aria-label="Sugestões" className="flex w-full flex-col gap-1.5">
                  {SUGGESTIONS.map((suggestion) => (
                    <li key={suggestion}>
                      <button
                        type="button"
                        onClick={() => {
                          setText(suggestion)
                          input.current?.focus()
                        }}
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-left text-sm text-slate-700 outline-none hover:border-slate-300 hover:bg-ink/[0.03] focus-visible:ring-2 focus-visible:ring-brand-500"
                      >
                        {suggestion}
                      </button>
                    </li>
                  ))}
                </ul>
              </li>
            )}
            {conversation.data.messages.map((message) => (
              <MessageItem
                key={message.id}
                message={message}
                reportId={reportId}
                baseVersion={baseVersion}
                dirty={dirty}
                stale={message.proposal ? stale(message.proposal) : false}
                busy={decide.isPending}
                error={decide.isError && decide.variables.proposal.id === message.proposal?.id ? runError(decide.error).message : null}
                onDecide={(proposal, action) => decide.mutate({ proposal, action })}
                canUse={isEmpty(definition)}
                onUse={(next) => onApplied({ definition: next, version: null })}
              />
            ))}
            {send.isPending && (
              <li className="flex flex-col items-end">
                <p className="max-w-[85%] rounded-2xl rounded-br-md bg-slate-100 px-3.5 py-2 text-sm whitespace-pre-wrap text-ink">{send.variables}</p>
              </li>
            )}
            {send.isPending && (
              <li role="status" className="flex items-center gap-2 py-1 text-sm">
                <AiMark thinking className="size-4" />
                <span className="ai-shimmer font-medium">{step ?? 'Analisando o pedido'}…</span>
              </li>
            )}
          </ol>
        )}
        <div ref={listEnd} />
      </div>

      <form onSubmit={submit} className="flex flex-col gap-2 px-3 pb-3">
        {send.isError && <Alert variant="error">{runError(send.error).message}</Alert>}
        <label htmlFor="copilot-message" className="sr-only">
          O que você quer mudar no relatório?
        </label>
        <div className="flex items-end gap-2 rounded-2xl border border-slate-200 bg-surface p-1.5 pl-3.5 transition focus-within:border-slate-300 focus-within:shadow-md">
          <textarea
            ref={input}
            id="copilot-message"
            rows={1}
            maxLength={2000}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={onKey}
            disabled={send.isPending || !conversation.data}
            placeholder="Peça ao Copilot…"
            className="max-h-32 min-h-8 flex-1 resize-none bg-transparent py-1.5 text-sm leading-5 outline-none [field-sizing:content] placeholder:text-slate-400 disabled:opacity-60"
          />
          <button
            type="submit"
            aria-label="Enviar"
            disabled={!text.trim() || send.isPending || !conversation.data}
            className="grid size-8 shrink-0 place-items-center rounded-full bg-primary text-on-primary outline-none transition hover:bg-primary-hover focus-visible:ring-2 focus-visible:ring-brand-500 disabled:bg-slate-200 disabled:text-slate-400"
          >
            <ArrowUp aria-hidden className="size-4" strokeWidth={2.25} />
          </button>
        </div>
        {remaining !== null && <p className="px-1 text-[11px] text-slate-500">Restam {remaining} mensagens hoje.</p>}
      </form>
    </section>
  )
}

const CLOSED: Record<Exclude<Proposal['status'], 'pending' | 'applied'>, string> = {
  rejected: 'Recusada.',
  expired: 'Não vale mais.',
  undone: 'Aplicada e desfeita.',
}

function MessageItem({
  message,
  reportId,
  baseVersion,
  dirty,
  stale,
  busy,
  error,
  onDecide,
  canUse,
  onUse,
}: {
  message: CopilotMessage
  reportId: string | null
  baseVersion: number | null
  dirty: boolean
  stale: boolean
  busy: boolean
  error: string | null
  onDecide: (proposal: Proposal, action: 'apply' | 'reject' | 'undo') => void
  canUse: boolean
  onUse: (definition: Document) => void
}) {
  const mine = message.role === 'user'
  const proposal = message.proposal
  if (message.number) {
    return (
      <li className="flex flex-col items-start gap-2">
        <NumberCard messageId={message.id} number={message.number} canUse={canUse} onUse={onUse} />
      </li>
    )
  }
  return (
    <li className={cn('flex flex-col gap-2', mine ? 'items-end' : 'items-start')}>
      <p
        className={cn(
          'text-sm whitespace-pre-wrap',
          mine
            ? 'max-w-[85%] rounded-2xl rounded-br-md bg-slate-100 px-3.5 py-2 text-ink'
            : message.kind === 'failed'
              ? 'max-w-full rounded-xl bg-amber-50 px-3 py-2 text-amber-900'
              : 'max-w-full leading-relaxed text-ink',
        )}
      >
        {message.content}
      </p>
      {proposal && (
        <div role="group" aria-label="Proposta do Copilot" className="w-full rounded-xl border border-slate-200 bg-raised p-3">
          <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">O Copilot quer fazer</p>
          <ul className="mt-1.5 flex flex-col gap-1">
            {proposal.summaries.map((summary, index) => (
              <li key={index} className="flex gap-1.5 text-sm text-slate-700">
                <Check aria-hidden className="mt-0.5 size-3.5 shrink-0 text-brand-700" />
                <span>{summary}</span>
              </li>
            ))}
          </ul>
          {error && (
            <Alert variant="error" className="mt-2">
              {error}
            </Alert>
          )}
          {proposal.status === 'pending' ? (
            stale ? (
              <p className="mt-2 text-xs text-slate-500">Você mexeu no relatório depois deste pedido. Peça de novo.</p>
            ) : (
              <>
                <p className="mt-2 text-xs text-slate-500">
                  {reportId === null
                    ? 'Aplicar muda o rascunho; depois é só salvar.'
                    : dirty
                      ? 'Aplicar salva uma versão nova com isto e as suas alterações ainda não salvas.'
                      : 'Aplicar salva uma versão nova do relatório.'}
                </p>
                <div className="mt-2 flex gap-2">
                  <Button size="sm" disabled={busy} onClick={() => onDecide(proposal, 'apply')}>
                    Aplicar
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => onDecide(proposal, 'reject')}>
                    Recusar
                  </Button>
                </div>
              </>
            )
          ) : proposal.status === 'applied' ? (
            <div className="mt-2 flex items-center gap-2 text-xs text-slate-600">
              <span>{proposal.result_version ? `Aplicada (versão ${proposal.result_version}).` : 'Aplicada.'}</span>
              {proposal.result_version !== null && reportId !== null && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy || dirty || proposal.result_version !== baseVersion}
                  title={
                    proposal.result_version !== baseVersion
                      ? 'Outra versão foi salva depois; use o histórico.'
                      : dirty
                        ? 'Salve ou descarte as suas alterações antes.'
                        : 'Volta à versão de antes'
                  }
                  onClick={() => onDecide(proposal, 'undo')}
                >
                  <Undo2 aria-hidden className="size-3.5" /> Desfazer
                </Button>
              )}
            </div>
          ) : (
            <p className="mt-2 text-xs text-slate-500">{CLOSED[proposal.status]}</p>
          )}
        </div>
      )}
    </li>
  )
}
