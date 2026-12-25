import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'

import type { CopilotMessage, NumberAnswer, Proposal } from './api'
import { CopilotPanel } from './CopilotPanel'

const DOC = { schema_version: 1, layout: { body: [] } }
const NEW_DOC = { schema_version: 1, layout: { body: [{ type: 'heading' }] } }

function proposal(overrides: Partial<Proposal> = {}): Proposal {
  return {
    id: 'p1',
    status: 'pending',
    summaries: ['Incluir a coluna “Salário”', 'Filtrar: Situação é igual a “ACTIVE”'],
    base_version: 3,
    result_version: null,
    ...overrides,
  }
}

function message(role: 'user' | 'assistant', content: string, extra: Partial<CopilotMessage> = {}): CopilotMessage {
  return { id: `${role}-${content}`, role, content, kind: role === 'user' ? null : 'answer', created_at: '2026-10-05T12:00:00Z', proposal: null, ...extra }
}

type Handler = (body: Record<string, unknown> | null) => Response

function setup({
  reportId = 'r1',
  baseVersion = 3,
  dirty = false,
  history = [] as CopilotMessage[],
  routes = {} as Record<string, Handler>,
} = {}) {
  const calls: { path: string; body: unknown }[] = []
  mockFetch((url, init) => {
    const path = url.replace('/api/v1', '')
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null
    calls.push({ path, body })
    if (routes[path]) return routes[path](body)
    if (path === '/copilot/conversations') return jsonResponse(200, { id: 'c1', report_id: reportId, messages: history })
  })
  const onApplied = vi.fn()
  const onUndone = vi.fn()
  const onClose = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <CopilotPanel
        reportId={reportId}
        baseVersion={baseVersion}
        definition={DOC}
        dirty={dirty}
        onApplied={onApplied}
        onUndone={onUndone}
        onClose={onClose}
      />
    </QueryClientProvider>,
  )
  return { calls, onApplied, onUndone, onClose }
}

afterEach(() => vi.unstubAllGlobals())

describe('Painel do Copilot', () => {
  it('pede, mostra “O Copilot quer fazer” e aplica (versão nova)', async () => {
    const user = userEvent.setup()
    const { calls, onApplied } = setup({
      routes: {
        '/copilot/conversations/c1/messages': () =>
          jsonResponse(200, {
            question: message('user', 'Inclua o salário e só os ativos'),
            answer: message('assistant', 'Incluo o salário e filtro os ativos.', { kind: 'proposal', proposal: proposal() }),
            definition: NEW_DOC,
            remaining_today: 17,
          }),
        '/copilot/proposals/p1/apply': () =>
          jsonResponse(200, { proposal: proposal({ status: 'applied', result_version: 4 }), version: 4, definition: NEW_DOC }),
      },
    })
    expect(await screen.findByText('Como posso ajudar?')).toBeInTheDocument()
    expect(screen.queryByText(/Não escreva dados pessoais/)).not.toBeInTheDocument()

    await user.type(screen.getByLabelText('O que você quer mudar no relatório?'), 'Inclua o salário e só os ativos{Enter}')
    const card = await screen.findByRole('group', { name: 'Proposta do Copilot' })
    expect(calls.find((c) => c.path === '/copilot/conversations/c1/messages')?.body).toEqual({
      message: 'Inclua o salário e só os ativos',
      definition: DOC,
      base_version: 3,
    })
    expect(screen.getByText('Incluo o salário e filtro os ativos.')).toBeInTheDocument()
    expect(within(card).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Incluir a coluna “Salário”',
      'Filtrar: Situação é igual a “ACTIVE”',
    ])
    expect(within(card).getByText('Aplicar salva uma versão nova do relatório.')).toBeInTheDocument()
    expect(screen.getByText(/Restam 17 mensagens hoje/)).toBeInTheDocument()

    await user.click(within(card).getByRole('button', { name: 'Aplicar' }))
    await waitFor(() => expect(onApplied).toHaveBeenCalledWith({ definition: NEW_DOC, version: 4 }))
    expect(await within(card).findByText('Aplicada (versão 4).')).toBeInTheDocument()
  })

  it('enquanto trabalha, mostra o que o Copilot está fazendo (passos do servidor)', async () => {
    const user = userEvent.setup()
    let push: (line: object) => void = () => {}
    let finish: () => void = () => {}
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        const encoder = new TextEncoder()
        push = (line) => controller.enqueue(encoder.encode(`${JSON.stringify(line)}\n`))
        finish = () => controller.close()
      },
    })
    setup({
      routes: {
        '/copilot/conversations/c1/messages': () =>
          new Response(stream, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } }),
      },
    })
    await screen.findByText('Como posso ajudar?')
    const box = screen.getByLabelText('O que você quer mudar no relatório?')
    await user.type(box, 'Inclua o salário{Enter}')
    expect(await screen.findByRole('status')).toHaveTextContent('Analisando o pedido…')
    // A mensagem sai da caixa na hora e a caixa fica bloqueada até o Copilot terminar.
    expect(box).toHaveValue('')
    expect(box).toBeDisabled()

    push({ type: 'step', text: 'Lendo o relatório e as tabelas do banco' })
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Lendo o relatório e as tabelas do banco…'))
    push({ type: 'step', text: 'Procurando “salário” nas tabelas' })
    // O mesmo texto troca conforme o trabalho anda (sem lista de passos feitos).
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Procurando “salário” nas tabelas…'))
    expect(screen.queryByText(/Lendo o relatório/)).not.toBeInTheDocument()

    push({
      type: 'result',
      question: message('user', 'Inclua o salário'),
      answer: message('assistant', 'Incluo o salário.', { kind: 'proposal', proposal: proposal() }),
      definition: NEW_DOC,
      remaining_today: 18,
    })
    finish()
    expect(await screen.findByRole('group', { name: 'Proposta do Copilot' })).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByText(/Restam 18 mensagens hoje/)).toBeInTheDocument()
    // Terminou: a caixa volta a funcionar, com o cursor nela.
    expect(box).toBeEnabled()
    expect(box).toHaveFocus()
  })

  it('recusar, erro do Copilot e resposta só em texto', async () => {
    const user = userEvent.setup()
    let sent = 0
    setup({
      history: [message('user', 'Inclua o salário'), message('assistant', 'Proposta', { kind: 'proposal', proposal: proposal() })],
      routes: {
        '/copilot/proposals/p1/reject': () => jsonResponse(200, { proposal: proposal({ status: 'rejected' }), version: null, definition: null }),
        '/copilot/conversations/c1/messages': () => {
          sent += 1
          return sent === 1
            ? errorResponse(429, 'copilot_daily_limit', 'Você já usou as 20 mensagens do Copilot de hoje.')
            : jsonResponse(200, {
                question: message('user', 'E agora?'),
                answer: message('assistant', 'Qual período você quer ver?'),
                definition: null,
                remaining_today: 3,
              })
        },
      },
    })
    const card = await screen.findByRole('group', { name: 'Proposta do Copilot' })
    await user.click(within(card).getByRole('button', { name: 'Recusar' }))
    expect(await within(card).findByText('Recusada.')).toBeInTheDocument()

    const box = screen.getByLabelText('O que você quer mudar no relatório?')
    await user.type(box, 'E agora?{Enter}')
    expect(await screen.findByText('Você já usou as 20 mensagens do Copilot de hoje.')).toBeInTheDocument()
    expect(box).toHaveValue('E agora?') // o texto fica para tentar de novo
    await user.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByText('Qual período você quer ver?')).toBeInTheDocument()
    expect(box).toHaveValue('')
  })

  it('proposta antiga não vale com alterações não salvas; desfazer só sem nada salvo depois', async () => {
    const user = userEvent.setup()
    const { onUndone, onClose } = setup({
      dirty: true,
      history: [
        message('assistant', 'Antiga', { kind: 'proposal', proposal: proposal({ id: 'p0' }) }),
        message('assistant', 'Aplicada', { kind: 'proposal', proposal: proposal({ id: 'p2', status: 'applied', result_version: 3 }) }),
      ],
      routes: {
        '/copilot/proposals/p2/undo': () => jsonResponse(200, { proposal: proposal({ id: 'p2', status: 'undone', result_version: 3 }), version: 4, definition: null }),
      },
    })
    const [old, applied] = await screen.findAllByRole('group', { name: 'Proposta do Copilot' })
    expect(within(old!).getByText('Você mexeu no relatório depois deste pedido. Peça de novo.')).toBeInTheDocument()
    expect(within(old!).queryByRole('button', { name: 'Aplicar' })).not.toBeInTheDocument()
    // Com alterações não salvas, desfazer espera (restaurar trocaria o rascunho).
    expect(within(applied!).getByRole('button', { name: /Desfazer/ })).toBeDisabled()
    expect(onUndone).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Fechar o Copilot' }))
    expect(onClose).toHaveBeenCalled()
  })

  it('desfazer chama o editor com a versão nova', async () => {
    const user = userEvent.setup()
    const { onUndone } = setup({
      history: [message('assistant', 'Aplicada', { kind: 'proposal', proposal: proposal({ id: 'p2', status: 'applied', result_version: 3 }) })],
      routes: {
        '/copilot/proposals/p2/undo': () => jsonResponse(200, { proposal: proposal({ id: 'p2', status: 'undone', result_version: 3 }), version: 4, definition: null }),
      },
    })
    const card = await screen.findByRole('group', { name: 'Proposta do Copilot' })
    await user.click(within(card).getByRole('button', { name: /Desfazer/ }))
    await waitFor(() => expect(onUndone).toHaveBeenCalledWith(4))
    expect(await within(card).findByText('Aplicada e desfeita.')).toBeInTheDocument()
  })

  it('no rascunho, aplicar só muda o documento', async () => {
    const user = userEvent.setup()
    const { onApplied, calls } = setup({
      reportId: null as unknown as string,
      history: [],
      routes: {
        '/copilot/conversations/c1/messages': () =>
          jsonResponse(200, {
            question: message('user', 'Título'),
            answer: message('assistant', 'Pronto.', { kind: 'proposal', proposal: proposal({ base_version: null }) }),
            definition: NEW_DOC,
            remaining_today: 19,
          }),
        '/copilot/proposals/p1/apply': () => jsonResponse(200, { proposal: proposal({ status: 'applied', base_version: null }), version: null, definition: NEW_DOC }),
      },
    })
    await screen.findByText('Como posso ajudar?')
    await user.type(screen.getByLabelText('O que você quer mudar no relatório?'), 'Título{Enter}')
    const card = await screen.findByRole('group', { name: 'Proposta do Copilot' })
    expect(calls[0]?.body).toEqual({ report_id: null })
    expect(calls[1]?.body).toMatchObject({ base_version: null })
    expect(within(card).getByText('Aplicar muda o rascunho; depois é só salvar.')).toBeInTheDocument()
    await user.click(within(card).getByRole('button', { name: 'Aplicar' }))
    await waitFor(() => expect(onApplied).toHaveBeenCalledWith({ definition: NEW_DOC, version: null }))
  })

  it('resposta com número: o número, como contou, a lista e usar como relatório', async () => {
    const user = userEvent.setup()
    const COUNT = { schema_version: 1, layout: { body: [{ type: 'data_table' }] } }
    const number = (value: string | null): NumberAnswer => ({
      label: 'Colaboradores ativos',
      summaries: ['Conta: quantidade de registros de Colaboradores', 'Filtrar: Situação é igual a “ACTIVE”'],
      definition: COUNT,
      value,
    })
    const { calls, onApplied } = setup({
      // Conversa reaberta: a resposta de antes vem sem o número (não é guardado).
      history: [message('assistant', 'Mostrei o número: Colaboradores ativos.', { id: 'm0', kind: 'number', number: number(null) })],
      routes: {
        '/copilot/messages/m0/number': () => jsonResponse(200, { value: '41' }),
        '/copilot/conversations/c1/messages': () =>
          jsonResponse(200, {
            question: message('user', 'Quantos ativos temos hoje?'),
            answer: message('assistant', 'Mostrei o número: Colaboradores ativos.', { id: 'm1', kind: 'number', number: number('42') }),
            definition: null,
            remaining_today: 16,
          }),
        '/reports/preview': () =>
          jsonResponse(200, {
            schema_version: 1,
            generated_at: '2026-10-10T13:00:00-03:00',
            page: { size: 'A4', orientation: 'portrait', margins_mm: [20, 15, 20, 15] },
            parameters: [],
            header: [],
            body: [{ type: 'paragraph', align: 'left', content: [{ text: 'A lista da conta', marks: [] }] }],
            footer: [],
            report: null,
            debug: null,
          }),
      },
    })
    const old = await screen.findByRole('group', { name: 'Resposta: Colaboradores ativos' })
    await user.click(within(old).getByRole('button', { name: 'Mostrar o número' }))
    expect(await within(old).findByText('41')).toBeInTheDocument()

    await user.type(screen.getByLabelText('O que você quer mudar no relatório?'), 'Quantos ativos temos hoje?{Enter}')
    await waitFor(() => expect(screen.getAllByRole('group', { name: 'Resposta: Colaboradores ativos' })).toHaveLength(2))
    const card = screen.getAllByRole('group', { name: 'Resposta: Colaboradores ativos' })[1]!
    expect(within(card).getByText('42')).toBeInTheDocument()
    expect(within(card).getByText('Filtrar: Situação é igual a “ACTIVE”')).toBeInTheDocument()
    // O texto guardado (sem o número) não aparece: o cartão fala por ele.
    expect(screen.queryByText('Mostrei o número: Colaboradores ativos.')).not.toBeInTheDocument()

    await user.click(within(card).getByRole('button', { name: 'Ver a lista' }))
    const dialog = await screen.findByRole('dialog', { name: 'Colaboradores ativos' })
    expect(await within(dialog).findByText('A lista da conta')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/reports/preview')?.body).toMatchObject({ definition: COUNT, values: {} })
    await user.click(within(dialog).getByRole('button', { name: 'Fechar a lista' }))
    expect(screen.queryByRole('dialog', { name: 'Colaboradores ativos' })).not.toBeInTheDocument()

    // Relatório ainda vazio: a conta pode virar o relatório.
    await user.click(within(card).getByRole('button', { name: 'Usar como relatório' }))
    expect(onApplied).toHaveBeenCalledWith({ definition: COUNT, version: null })
  })

  it('conversa vazia: as sugestões vão para a caixa, sem enviar', async () => {
    const user = userEvent.setup()
    const { calls } = setup({})
    await screen.findByText('Como posso ajudar?')
    await user.click(within(screen.getByRole('list', { name: 'Sugestões' })).getByRole('button', { name: 'Mostre só os ativos' }))
    const box = screen.getByLabelText('O que você quer mudar no relatório?')
    expect(box).toHaveValue('Mostre só os ativos')
    expect(box).toHaveFocus()
    expect(calls.some((call) => call.path.endsWith('/messages'))).toBe(false)
  })
})
