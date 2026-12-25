import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { renderPage } from '@/test/render'

import { SignupPage } from './SignupPage'

const PASSWORD = 'uma frase longa e segura'

async function fillForm(overrides: Partial<Record<string, string>> = {}) {
  const user = userEvent.setup()
  const values = {
    'Nome completo': 'Joana Souza',
    'E-mail corporativo': 'joana@empresa.example.com',
    'Nome da empresa': 'Empresa Exemplo',
    Senha: PASSWORD,
    'Confirme a senha': PASSWORD,
    ...overrides,
  }
  for (const [label, value] of Object.entries(values)) {
    if (value) await user.type(screen.getByLabelText(label), value)
  }
  await user.click(screen.getByRole('button', { name: 'Criar conta' }))
}

describe('SignupPage', () => {
  it('valida no navegador antes de enviar', async () => {
    const fetchMock = mockFetch((url) => (url.endsWith('/auth/config') ? jsonResponse(200, { signup_enabled: true }) : undefined))
    renderPage(<SignupPage />, { path: '/cadastro' })
    await screen.findByRole('heading', { name: 'Criar conta' })

    await fillForm({ 'Confirme a senha': 'outra coisa qualquer' })

    expect(screen.getByText('As senhas não conferem.')).toBeInTheDocument()
    expect(screen.getByLabelText('Confirme a senha')).toHaveAttribute('aria-invalid', 'true')
    expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/auth/signup'))).toBe(false)
  })

  it('envia o cadastro e orienta a confirmar o e-mail', async () => {
    let body: Record<string, string> = {}
    mockFetch((url, init) => {
      if (url.endsWith('/auth/config')) return jsonResponse(200, { signup_enabled: true })
      if (url.endsWith('/auth/signup')) {
        body = JSON.parse(String(init?.body))
        return jsonResponse(202, { message: 'ok' })
      }
    })
    renderPage(<SignupPage />, { path: '/cadastro' })
    await screen.findByRole('heading', { name: 'Criar conta' })
    await fillForm()

    expect(await screen.findByRole('heading', { name: 'Confirme seu e-mail' })).toBeInTheDocument()
    expect(screen.getByText('joana@empresa.example.com')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reenviar e-mail de confirmação' })).toBeInTheDocument()
    expect(body).toEqual({
      full_name: 'Joana Souza',
      email: 'joana@empresa.example.com',
      organization_name: 'Empresa Exemplo',
      password: PASSWORD,
    })
  })

  it('mostra o erro de senha fraca do servidor no campo', async () => {
    mockFetch((url) => {
      if (url.endsWith('/auth/config')) return jsonResponse(200, { signup_enabled: true })
      if (url.endsWith('/auth/signup')) return errorResponse(400, 'weak_password', 'A senha não pode conter o seu e-mail.')
    })
    renderPage(<SignupPage />, { path: '/cadastro' })
    await screen.findByRole('heading', { name: 'Criar conta' })
    await fillForm()

    expect(await screen.findByText('A senha não pode conter o seu e-mail.')).toBeInTheDocument()
    expect(screen.getByLabelText('Senha')).toHaveAttribute('aria-invalid', 'true')
  })

  it('informa quando o cadastro público está desabilitado', async () => {
    mockFetch((url) => (url.endsWith('/auth/config') ? jsonResponse(200, { signup_enabled: false }) : undefined))
    renderPage(<SignupPage />, { path: '/cadastro' })
    expect(await screen.findByRole('heading', { name: 'Cadastro indisponível' })).toBeInTheDocument()
  })
})
