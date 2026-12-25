import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { jsonResponse, mockFetch } from '@/test/http'
import { renderPage } from '@/test/render'

import { ScheduleFormPage } from './ScheduleFormPage'

afterEach(() => vi.unstubAllGlobals())

const REPORTS = [
  { id: 'r1', code: 7, name: 'Admitidos', category: { id: 'c1', name: 'Cadastro', parent: { id: 'p', name: 'Colaborador' } } },
  { id: 'r2', code: 3, name: 'Desligados', category: { id: 'c1', name: 'Cadastro', parent: { id: 'p', name: 'Colaborador' } } },
]
const QUESTIONS = [
  { key: 'desde', label: 'Admitidos desde', type: 'date', required: false, multiple: false, options: null, default: '2026-10-01', relative_default: 'month_start' },
  { key: 'situacao', label: 'Situação', type: 'text', required: true, multiple: false, options: [{ value: 'ACTIVE', label: 'Ativo' }, { value: 'TERMINATED', label: 'Desligado' }], default: null },
]

function setup(save: (body: unknown) => Response) {
  let sent: unknown = null
  mockFetch((url, init) => {
    const path = url.replace('/api/v1', '')
    if (path === '/reports') return jsonResponse(200, REPORTS)
    if (path === '/reports/r1/parameters') return jsonResponse(200, QUESTIONS)
    if (path === '/schedules/fields') return jsonResponse(200, { relatorio: 'nome do relatório', mes_anterior: 'mês anterior' })
    if (path === '/schedules/preview')
      return jsonResponse(200, { description: 'Segundas e sextas às 07:30', next_runs: ['2026-10-09T10:30:00Z', '2026-10-12T10:30:00Z', '2026-10-16T10:30:00Z'] })
    if (path === '/schedules' && init?.method === 'POST') {
      sent = JSON.parse(String(init.body))
      return save(sent)
    }
  })
  renderPage(<ScheduleFormPage />, { path: '/agendamentos/novo', url: '/agendamentos/novo?relatorio=r1' })
  return () => sent
}

describe('Novo agendamento', () => {
  it('monta quando, respostas e formato e salva', async () => {
    const user = userEvent.setup()
    const sent = setup(() =>
      jsonResponse(201, { id: 's1', report: { id: 'r1', code: 7, name: 'Admitidos', folder: null }, description: 'Segundas e sextas às 07:30', next_run_at: '2026-10-09T10:30:00Z' }),
    )
    expect(await screen.findByRole('option', { name: '007 Admitidos' })).toBeInTheDocument()
    expect(screen.getByLabelText('Relatório')).toHaveValue('r1')

    // Segunda a sexta é o começo; fica segunda e sexta.
    for (const day of ['terça', 'quarta', 'quinta']) await user.click(screen.getByRole('button', { name: day }))
    const time = screen.getByLabelText('Horário')
    await user.clear(time)
    await user.type(time, '07:30')
    expect(await screen.findByText(/Segundas e sextas às 07:30\./)).toBeInTheDocument()

    const since = await screen.findByLabelText('Admitidos desde (opcional)')
    expect(within(since).getByRole('option', { selected: true })).toHaveTextContent(
      'Como no relatório (padrão do relatório: início do mês do envio)',
    )
    await user.selectOptions(since, 'relative:previous_month_start')
    await user.selectOptions(screen.getByLabelText('Situação'), 'fixed')
    await user.selectOptions(screen.getByLabelText('Situação: resposta'), 'ACTIVE')
    await user.click(screen.getByLabelText('Excel'))

    // E-mail: destinatários (um por linha ou com vírgula) e o assunto com um campo automático.
    await user.type(screen.getByLabelText('Para'), 'rh@empresa.com.br, chefe@empresa.com.br')
    expect(screen.getByText(/2 destinatários\./)).toBeInTheDocument()
    const subject = screen.getByLabelText('Assunto')
    await user.clear(subject)
    await user.type(subject, 'Admitidos de ')
    await user.click(screen.getByRole('button', { name: '{mes_anterior}' }))
    expect(subject).toHaveValue('Admitidos de {mes_anterior}')
    await user.click(screen.getByLabelText('Não mandar nada'))
    await user.click(screen.getByRole('button', { name: 'Criar agendamento' }))

    await waitFor(() =>
      expect(sent()).toEqual({
        report_id: 'r1',
        frequency: 'weekly',
        weekdays: [0, 4],
        month_day: null,
        time_of_day: '07:30',
        formats: ['pdf', 'excel'],
        answers: { desde: { relative: 'previous_month_start' }, situacao: { value: 'ACTIVE' } },
        recipients: ['rh@empresa.com.br', 'chefe@empresa.com.br'],
        subject: 'Admitidos de {mes_anterior}',
        body: 'Olá,\n\nSegue em anexo o relatório “{relatorio}”, gerado em {data} às {hora}.\n\nAtenciosamente,\n{remetente}',
        empty_behavior: 'skip',
      }),
    )
    expect(await screen.findByTestId('location')).toHaveTextContent('/agendamentos')
  })

  it('mostra o problema na pergunta e no e-mail certos', async () => {
    const user = userEvent.setup()
    setup(() =>
      jsonResponse(422, {
        error: {
          code: 'invalid_email_setup',
          message: 'A empresa só permite enviar para empresa.com.br: fora@gmail.com.',
          details: [{ path: 'recipients', message: 'A empresa só permite enviar para empresa.com.br: fora@gmail.com.' }],
        },
      }),
    )
    await screen.findByLabelText('Situação')
    await user.type(screen.getByLabelText('Para'), 'fora@gmail.com')
    // Pergunta obrigatória sem resposta: nem chega a ir para o servidor.
    await user.click(screen.getByRole('button', { name: 'Criar agendamento' }))
    expect(await screen.findByText('Informe “Situação”.')).toBeInTheDocument()
    expect(screen.getByText('Confira o que está marcado acima.')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Situação: resposta'), 'ACTIVE')
    await user.click(screen.getByRole('button', { name: 'Criar agendamento' }))
    expect(await screen.findByText('A empresa só permite enviar para empresa.com.br: fora@gmail.com.')).toBeInTheDocument()
  })
})
