import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { renderPage } from '@/test/render'

import { AcceptInvitationPage } from './AcceptInvitationPage'
import type { Member, RoleOption } from './api'
import { UsersPage } from './UsersPage'

const ROLES: RoleOption[] = [
  { key: 'admin', name: 'Administrador', description: 'Acesso total à organização' },
  { key: 'analyst', name: 'Analista', description: 'Cria e exporta relatórios com os campos autorizados' },
  { key: 'viewer', name: 'Visualizador', description: 'Executa e exporta relatórios autorizados' },
]

function member(overrides: Partial<Member>): Member {
  return {
    id: 'u1',
    full_name: 'Ana Admin',
    email: 'ana@example.com',
    roles: [ROLES[0]!],
    status: 'active',
    is_you: false,
    last_login_at: null,
    invited_at: null,
    invite_expires_at: null,
    ...overrides,
  }
}

const ME = member({ id: 'me', is_you: true, last_login_at: new Date().toISOString() })
const BIA = member({ id: 'bia', full_name: 'Bia Souza', email: 'bia@example.com', roles: [ROLES[2]!] })
const CAIO = member({
  id: 'caio',
  full_name: 'Caio Lima',
  email: 'caio@example.com',
  roles: [ROLES[1]!],
  status: 'invite_expired',
  invited_at: '2026-09-20T12:00:00Z',
})

type Calls = { method: string; path: string; body: unknown }[]

function setup(routes: Record<string, (body: unknown) => Response> = {}) {
  const calls: Calls = []
  let list = [ME, BIA, CAIO]
  mockFetch((url, init) => {
    const path = url.replace('/api/v1', '')
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : null
    calls.push({ method, path, body })
    const key = `${method} ${path}`
    if (routes[key]) {
      const response = routes[key](body)
      if (response.ok && method !== 'GET' && response.status !== 204) {
        void response
          .clone()
          .json()
          .then((changed: Member) => {
            list = list.some((m) => m.id === changed.id) ? list.map((m) => (m.id === changed.id ? changed : m)) : [...list, changed]
          })
      }
      return response
    }
    if (key === 'GET /users') return jsonResponse(200, list)
    if (key === 'GET /users/roles') return jsonResponse(200, ROLES)
    if (key === 'GET /auth/config') return jsonResponse(200, { signup_enabled: true, dev_mailbox_url: null })
  })
  renderPage(<UsersPage />, { path: '/usuarios' })
  return calls
}

describe('UsersPage', () => {
  it('lista as pessoas com papel e situação; sem ações na própria linha', async () => {
    setup()
    const table = await screen.findByRole('table', { name: 'Pessoas' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/Ana Admin.*você.*Administrador.*Ativo.*Último acesso agora/),
      expect.stringMatching(/Bia Souza.*Visualizador.*Ativo.*Ainda não entrou/),
      expect.stringMatching(/Caio Lima.*Analista.*Convite vencido.*reenvie o convite/),
    ])
    expect(within(rows[0]!).queryByRole('button', { name: /Ações/ })).not.toBeInTheDocument()
    expect(screen.getByText('2 pessoas ativas · 1 convite pendente')).toBeInTheDocument()
  })

  it('convida com o papel mais restrito por padrão', async () => {
    const user = userEvent.setup()
    const calls = setup({
      'POST /users/invitations': () =>
        jsonResponse(201, member({ id: 'new', full_name: 'Duda', email: 'duda@example.com', status: 'invited' })),
    })
    await user.click(await screen.findByRole('button', { name: 'Convidar pessoa' }))
    const dialog = screen.getByRole('dialog', { name: 'Convidar pessoa' })
    expect(within(dialog).getByLabelText('Papel')).toHaveValue('viewer')
    expect(within(dialog).getByText('Executa e exporta relatórios autorizados')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Nome'), 'Duda')
    await user.type(within(dialog).getByLabelText('E-mail'), 'duda@example.com')
    await user.selectOptions(within(dialog).getByLabelText('Papel'), 'analyst')
    await user.click(within(dialog).getByRole('button', { name: 'Enviar convite' }))
    expect(await screen.findByText('Convite enviado para duda@example.com. O link vale por 7 dias.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ full_name: 'Duda', email: 'duda@example.com', role: 'analyst' })
  })

  it('erro do convite fica na janela', async () => {
    const user = userEvent.setup()
    setup({ 'POST /users/invitations': () => errorResponse(409, 'email_taken', 'Este e-mail já tem uma conta no RelatAI.') })
    await user.click(await screen.findByRole('button', { name: 'Convidar pessoa' }))
    const dialog = screen.getByRole('dialog', { name: 'Convidar pessoa' })
    await user.type(within(dialog).getByLabelText('Nome'), 'Bia')
    await user.type(within(dialog).getByLabelText('E-mail'), 'bia@example.com')
    await user.click(within(dialog).getByRole('button', { name: 'Enviar convite' }))
    expect(await within(dialog).findByText('Este e-mail já tem uma conta no RelatAI.')).toBeInTheDocument()
  })

  it('troca o papel, desativa (com confirmação) e reenvia convite', async () => {
    const user = userEvent.setup()
    const calls = setup({
      'PUT /users/bia/role': () => jsonResponse(200, { ...BIA, roles: [ROLES[1]!] }),
      'POST /users/bia/deactivate': () => jsonResponse(200, { ...BIA, status: 'inactive' }),
      'POST /users/caio/invitation': () => jsonResponse(200, { ...CAIO, status: 'invited' }),
    })
    await user.click(await screen.findByRole('button', { name: 'Ações de Bia Souza' }))
    await user.click(screen.getByRole('menuitem', { name: 'Trocar papel…' }))
    const dialog = screen.getByRole('dialog', { name: 'Trocar papel' })
    expect(within(dialog).getByRole('button', { name: 'Salvar' })).toBeDisabled()
    await user.click(within(dialog).getByLabelText(/Analista/))
    await user.click(within(dialog).getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Bia Souza agora é Analista.')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/users/bia/role')?.body).toEqual({ role: 'analyst' })

    await user.click(screen.getByRole('button', { name: 'Ações de Bia Souza' }))
    await user.click(screen.getByRole('menuitem', { name: 'Desativar' }))
    const confirm = screen.getByRole('dialog', { name: 'Desativar pessoa?' })
    expect(confirm).toHaveTextContent('sai na hora de todos os aparelhos')
    await user.click(within(confirm).getByRole('button', { name: 'Desativar' }))
    expect(await screen.findByText('Acesso de Bia Souza desativado.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Ações de Caio Lima' }))
    expect(screen.getByRole('menuitem', { name: 'Cancelar convite' })).toBeInTheDocument()
    await user.click(screen.getByRole('menuitem', { name: 'Reenviar convite' }))
    expect(await screen.findByText(/Convite reenviado para caio@example.com/)).toBeInTheDocument()
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/users/caio/invitation')).toBe(true))
  })
})

describe('AcceptInvitationPage', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/convite#token=token-de-convite-1234567890')
  })

  it('mostra o convite e cria a senha', async () => {
    const user = userEvent.setup()
    let accepted: unknown = null
    mockFetch((url, init) => {
      if (url.endsWith('/auth/invitation/check'))
        return jsonResponse(200, { email: 'duda@example.com', full_name: 'Duda Reis', organization_name: 'Acme' })
      if (url.endsWith('/auth/invitation/accept')) {
        accepted = JSON.parse(String(init?.body))
        return jsonResponse(200, { email: 'duda@example.com' })
      }
    })
    renderPage(<AcceptInvitationPage />, { path: '/convite' })
    expect(await screen.findByRole('heading', { name: 'Boas-vindas, Duda' })).toBeInTheDocument()
    expect(screen.getByText('Acme')).toBeInTheDocument()
    expect(window.location.hash).toBe('')
    await user.type(screen.getByLabelText('Senha'), 'uma frase comprida')
    await user.type(screen.getByLabelText('Confirme a senha'), 'outra coisa')
    await user.click(screen.getByRole('button', { name: 'Criar senha' }))
    expect(screen.getByText('As senhas não conferem.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Confirme a senha'))
    await user.type(screen.getByLabelText('Confirme a senha'), 'uma frase comprida')
    await user.click(screen.getByRole('button', { name: 'Criar senha' }))
    await waitFor(() =>
      expect(accepted).toEqual({ token: 'token-de-convite-1234567890', new_password: 'uma frase comprida' }),
    )
  })

  it('convite vencido', async () => {
    mockFetch((url) => (url.endsWith('/auth/invitation/check') ? errorResponse(400, 'invalid_link', 'Inválido.') : undefined))
    renderPage(<AcceptInvitationPage />, { path: '/convite' })
    expect(await screen.findByRole('heading', { name: 'Convite inválido ou vencido' })).toBeInTheDocument()
    expect(screen.getByText(/Peça um novo convite/)).toBeInTheDocument()
  })
})
