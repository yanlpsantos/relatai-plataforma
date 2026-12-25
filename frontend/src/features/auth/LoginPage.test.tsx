import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/lib/api'
import { jsonResponse, mockFetch } from '@/test/http'
import { anonymousAuth, renderPage } from '@/test/render'

import type { AuthContextValue } from './auth-context'
import { LoginPage } from './LoginPage'

function renderLogin(auth: AuthContextValue = anonymousAuth(), state?: unknown) {
  return renderPage(<LoginPage />, { path: '/login', auth, state })
}

describe('LoginPage', () => {
  let resendCalls: string[]

  beforeEach(() => {
    resendCalls = []
    mockFetch((url, init) => {
      if (url.endsWith('/auth/config')) return jsonResponse(200, { signup_enabled: true })
      if (url.endsWith('/auth/resend-verification')) {
        resendCalls.push(JSON.parse(String(init?.body)).email)
        return jsonResponse(202, { message: 'ok' })
      }
    })
  })

  it('envia e-mail (sem espaços) e senha', async () => {
    const { auth } = renderLogin()
    const user = userEvent.setup()

    const submit = screen.getByRole('button', { name: 'Entrar' })
    expect(submit).toBeDisabled()

    await user.type(screen.getByLabelText('E-mail'), '  admin@example.com ')
    await user.type(screen.getByLabelText('Senha'), 'minha-senha-secreta')
    await user.click(submit)

    expect(auth.login).toHaveBeenCalledWith('admin@example.com', 'minha-senha-secreta')
  })

  it('mostra a mensagem da API quando as credenciais são inválidas', async () => {
    renderLogin(
      anonymousAuth({
        login: vi.fn().mockRejectedValue(new ApiError(401, 'invalid_credentials', 'E-mail ou senha inválidos.')),
      }),
    )
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('E-mail'), 'admin@example.com')
    await user.type(screen.getByLabelText('Senha'), 'errada')
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('E-mail ou senha inválidos.')
    expect(screen.getByRole('button', { name: 'Entrar' })).toBeEnabled()
  })

  it('oferece reenvio da confirmação quando o e-mail não foi confirmado', async () => {
    renderLogin(
      anonymousAuth({
        login: vi.fn().mockRejectedValue(new ApiError(403, 'email_not_verified', 'Seu e-mail ainda não foi confirmado.')),
      }),
    )
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('E-mail'), 'nova@example.com')
    await user.type(screen.getByLabelText('Senha'), 'senha-qualquer-123')
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    await user.click(await screen.findByRole('button', { name: 'Reenviar e-mail de confirmação' }))
    expect(await screen.findByText(/enviamos um novo link/)).toBeInTheDocument()
    expect(resendCalls).toEqual(['nova@example.com'])
    expect(screen.getByRole('button', { name: /Reenviar novamente em \d+s/ })).toBeDisabled()
  })

  it('mostra aviso e e-mail vindos da confirmação', () => {
    renderLogin(anonymousAuth(), { email: 'nova@example.com', notice: 'E-mail confirmado. Entre com sua senha.' })
    expect(screen.getByRole('status')).toHaveTextContent('E-mail confirmado')
    expect(screen.getByLabelText('E-mail')).toHaveValue('nova@example.com')
  })

  it('mostra o aviso deixado pelo encerramento da sessão', () => {
    renderLogin(anonymousAuth({ notice: 'Sua sessão expirou. Entre novamente.' } as Partial<AuthContextValue>))
    expect(screen.getByRole('status')).toHaveTextContent('Sua sessão expirou')
  })

  it('leva ao "Esqueci minha senha" com o e-mail já digitado', async () => {
    renderLogin()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('E-mail'), 'ana@example.com')
    await user.click(screen.getByRole('link', { name: 'Esqueci minha senha' }))
    expect(screen.getByTestId('location')).toHaveTextContent('/esqueci-senha {"email":"ana@example.com"}')
  })

  it('mostra o link de cadastro quando o cadastro público está ativo', async () => {
    renderLogin()
    expect(await screen.findByRole('link', { name: 'Criar conta' })).toHaveAttribute('href', '/cadastro')
  })

  it('depois de entrar, vai sempre para a tela inicial (mesmo vindo de outra página)', () => {
    renderLogin({ ...anonymousAuth(), status: 'authenticated' } as AuthContextValue, { from: '/relatorios' })
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/ /)
  })
})
