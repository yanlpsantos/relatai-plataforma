import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { renderPage } from '@/test/render'

import { ForgotPasswordPage } from './ForgotPasswordPage'
import { ResetPasswordPage } from './ResetPasswordPage'

const NEW_PASSWORD = 'outra frase bem comprida'

describe('ForgotPasswordPage', () => {
  it('envia o pedido e mostra a mesma confirmação para qualquer e-mail', async () => {
    let sent = ''
    mockFetch((url, init) => {
      if (url.endsWith('/auth/config')) return jsonResponse(200, { signup_enabled: true, dev_mailbox_url: null })
      if (url.endsWith('/auth/password/forgot')) {
        sent = JSON.parse(String(init?.body)).email
        return jsonResponse(202, { message: 'ok' })
      }
    })
    renderPage(<ForgotPasswordPage />, { path: '/esqueci-senha', state: { email: 'ana@example.com' } })

    expect(screen.getByLabelText('E-mail')).toHaveValue('ana@example.com')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Enviar link' }))

    expect(await screen.findByRole('heading', { name: 'Verifique seu e-mail' })).toBeInTheDocument()
    expect(screen.getByText(/Se houver uma conta com/)).toHaveTextContent('ana@example.com')
    expect(sent).toBe('ana@example.com')
  })

  it('aponta a caixa local quando está em desenvolvimento', async () => {
    mockFetch((url) => {
      if (url.endsWith('/auth/config'))
        return jsonResponse(200, { signup_enabled: true, dev_mailbox_url: 'http://localhost:8025' })
      if (url.endsWith('/auth/password/forgot')) return jsonResponse(202, { message: 'ok' })
    })
    renderPage(<ForgotPasswordPage />, { path: '/esqueci-senha', state: { email: 'ana@example.com' } })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Enviar link' }))

    const link = await screen.findByRole('link', { name: /Abrir a caixa de entrada local/ })
    expect(link).toHaveAttribute('href', 'http://localhost:8025')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })
})

describe('ResetPasswordPage', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/redefinir-senha#token=token-de-redefinicao-123456')
  })

  it('mostra link inválido e oferece pedir outro', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/password/reset/check') ? errorResponse(400, 'invalid_link', 'Inválido.') : undefined,
    )
    renderPage(<ResetPasswordPage />, { path: '/redefinir-senha' })

    expect(await screen.findByRole('heading', { name: 'Link inválido ou expirado' })).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Pedir um novo link' }))
    expect(screen.getByTestId('location')).toHaveTextContent('/esqueci-senha')
  })

  it('valida, redefine e leva ao login com aviso', async () => {
    let body: Record<string, string> = {}
    mockFetch((url, init) => {
      if (url.endsWith('/auth/password/reset/check')) return jsonResponse(200, { email: 'ana@example.com' })
      if (url.endsWith('/auth/password/reset')) {
        body = JSON.parse(String(init?.body))
        return jsonResponse(200, { email: 'ana@example.com' })
      }
    })
    renderPage(<ResetPasswordPage />, { path: '/redefinir-senha' })

    expect(await screen.findByRole('heading', { name: 'Criar nova senha' })).toBeInTheDocument()
    expect(window.location.hash).toBe('')
    const user = userEvent.setup()

    await user.type(screen.getByLabelText('Nova senha'), NEW_PASSWORD)
    await user.type(screen.getByLabelText('Confirme a nova senha'), 'diferente')
    await user.click(screen.getByRole('button', { name: 'Salvar nova senha' }))
    expect(screen.getByText('As senhas não conferem.')).toBeInTheDocument()

    await user.clear(screen.getByLabelText('Confirme a nova senha'))
    await user.type(screen.getByLabelText('Confirme a nova senha'), NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Salvar nova senha' }))

    expect(await screen.findByTestId('location')).toHaveTextContent('/login')
    expect(screen.getByTestId('location')).toHaveTextContent('Senha redefinida')
    expect(body).toEqual({ token: 'token-de-redefinicao-123456', new_password: NEW_PASSWORD })
  })

  it('mostra a regra de senha do servidor no campo', async () => {
    mockFetch((url) => {
      if (url.endsWith('/auth/password/reset/check')) return jsonResponse(200, { email: 'ana@example.com' })
      if (url.endsWith('/auth/password/reset'))
        return errorResponse(400, 'weak_password', 'A senha não pode conter o seu e-mail.')
    })
    renderPage(<ResetPasswordPage />, { path: '/redefinir-senha' })
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Nova senha'), 'ana-example-senha')
    await user.type(screen.getByLabelText('Confirme a nova senha'), 'ana-example-senha')
    await user.click(screen.getByRole('button', { name: 'Salvar nova senha' }))

    expect(await screen.findByText('A senha não pode conter o seu e-mail.')).toBeInTheDocument()
  })
})
