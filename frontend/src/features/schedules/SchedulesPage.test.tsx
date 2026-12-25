import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import type { Schedule } from './api'
import { SchedulesPage } from './SchedulesPage'

afterEach(() => vi.unstubAllGlobals())

const ONLINE = { online: true, last_seen_at: new Date().toISOString(), queued: 0, running: 0 }

function schedule(overrides: Partial<Schedule> = {}): Schedule {
  return {
    id: 's1',
    report: { id: 'r1', code: 7, name: 'Colaboradores ativos', folder: 'Colaborador › Cadastro' },
    frequency: 'weekly',
    weekdays: [0, 4],
    month_day: null,
    time_of_day: '08:00',
    description: 'Segundas e sextas às 08:00',
    formats: ['pdf', 'excel'],
    answers: {},
    recipients: ['rh@empresa.com.br'],
    subject: '{relatorio} — {data}',
    body: 'Olá',
    empty_behavior: 'send',
    active: true,
    paused_reason: null,
    next_run_at: '2026-10-09T11:00:00Z',
    last_run: { status: 'failed', at: new Date().toISOString(), error: 'O banco de dados não respondeu.' },
    created_by: { id: 'u1', full_name: 'Ana Admin' },
    can_edit: true,
    ...overrides,
  }
}

function setup(status: object, schedules: Schedule[] = [], routes: Record<string, () => Response> = {}, permissions?: string[]) {
  const calls: string[] = []
  mockFetch((url, init) => {
    const path = url.replace('/api/v1', '')
    calls.push(`${init?.method ?? 'GET'} ${path}`)
    const route = routes[`${init?.method ?? 'GET'} ${path}`]
    if (route) return route()
    if (path === '/jobs/status') return jsonResponse(200, status)
    if (path === '/schedules') return jsonResponse(200, schedules)
  })
  renderPage(<SchedulesPage />, { path: '/agendamentos', ...(permissions && { auth: authenticatedAuth(permissions) }) })
  return calls
}

describe('Agendamentos', () => {
  it('robô ligado não ocupa a tela; sem agendamentos', async () => {
    setup({ ...ONLINE, queued: 2, running: 1 })
    expect(await screen.findByText('Nenhum agendamento ainda')).toBeInTheDocument()
    expect(screen.queryByText(/Robô de envios/)).not.toBeInTheDocument()
    expect(screen.queryByText(/rodam sozinhos/)).not.toBeInTheDocument()
  })

  it('robô desligado avisa que nada roda', async () => {
    setup({ online: false, last_seen_at: new Date(Date.now() - 3 * 3600_000).toISOString(), queued: 0, running: 0 })
    expect(await screen.findByText('Robô de envios desligado.')).toBeInTheDocument()
    expect(screen.getByText(/nada agendado\s+roda/)).toBeInTheDocument()
    expect(screen.getByText('Último sinal há 3 horas.')).toBeInTheDocument()
  })

  it('lista com o próximo envio, o último resultado e as ações', async () => {
    const user = userEvent.setup()
    const calls = setup(ONLINE, [schedule(), schedule({ id: 's2', active: false, next_run_at: null, last_run: null, can_edit: false, paused_reason: 'Quem criou o agendamento foi desativado.' })], {
      'POST /schedules/s1/pause': () => jsonResponse(200, schedule({ active: false, next_run_at: null })),
    })
    const table = await screen.findByRole('table', { name: 'Agendamentos' })
    const [first, second] = within(table).getAllByRole('row').slice(1)
    expect(first).toHaveTextContent('007 Colaboradores ativos')
    expect(first).toHaveTextContent('Segundas e sextas às 08:00')
    expect(first).toHaveTextContent(/sex\.?, 09\/10 às 08:00/)
    expect(first).toHaveTextContent('Último: falhou agora — O banco de dados não respondeu.')
    expect(first).toHaveTextContent('1 destinatário · Colaborador › Cadastro · criado por Ana Admin')
    expect(second).toHaveTextContent('Pausado')
    expect(second).toHaveTextContent('Quem criou o agendamento foi desativado.')
    expect(within(second!).queryByRole('button', { name: /Ações/ })).not.toBeInTheDocument()
    expect(within(first!).getByRole('button', { name: /Ações do agendamento/ })).toBeInTheDocument()

    // O liga/desliga pausa e retoma.
    await user.click(within(first!).getByRole('switch', { name: /Ligar ou pausar/ }))
    expect(await screen.findByText('Agendamento pausado: nada roda até ele ser retomado.')).toBeInTheDocument()
    await waitFor(() => expect(calls).toContain('POST /schedules/s1/pause'))
  })

  it('quem administra a empresa limita os domínios aqui mesmo, junto dos agendamentos', async () => {
    const user = userEvent.setup()
    const routes = {
      'GET /organization/email-domains': () => jsonResponse(200, { domains: [] }),
      'PUT /organization/email-domains': () => jsonResponse(200, { domains: ['empresa.com.br'] }),
    }
    const calls = setup(ONLINE, [], routes, ['organization:manage'])
    const box = await screen.findByLabelText(/Domínios permitidos/)
    await waitFor(() => expect(box).toBeEnabled())
    await user.type(box, 'Empresa.com.br')
    await user.click(screen.getByRole('button', { name: 'Salvar domínios' }))
    expect(await screen.findByText('Relatórios agendados só vão para e-mails de empresa.com.br.')).toBeInTheDocument()
    expect(calls).toContain('PUT /organization/email-domains')
  })

  it('sem essa permissão, a configuração de domínios não aparece', async () => {
    setup(ONLINE)
    expect(await screen.findByText('Nenhum agendamento ainda')).toBeInTheDocument()
    expect(screen.queryByLabelText(/Domínios permitidos/)).not.toBeInTheDocument()
  })
})
