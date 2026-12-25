import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { renderPage } from '@/test/render'

import { VerifyEmailPage } from './VerifyEmailPage'

describe('VerifyEmailPage', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/verificar-email#token=token-de-teste-1234567890')
  })

  it('confirma o e-mail, limpa o token da URL e leva ao login', async () => {
    let sentToken = ''
    mockFetch((url, init) => {
      if (url.endsWith('/auth/verify-email')) {
        sentToken = JSON.parse(String(init?.body)).token
        return jsonResponse(200, { status: 'verified', email: 'joana@example.com' })
      }
    })
    renderPage(<VerifyEmailPage />, { path: '/verificar-email' })

    expect(await screen.findByRole('heading', { name: 'E-mail confirmado' })).toBeInTheDocument()
    expect(sentToken).toBe('token-de-teste-1234567890')
    expect(window.location.hash).toBe('')

    await userEvent.setup().click(screen.getByRole('button', { name: 'Ir para o login' }))
    expect(screen.getByTestId('location')).toHaveTextContent('/login')
    expect(screen.getByTestId('location')).toHaveTextContent('joana@example.com')
  })

  it('oferece novo envio quando o link é inválido', async () => {
    mockFetch((url) => {
      if (url.endsWith('/auth/verify-email')) return errorResponse(400, 'invalid_link', 'Este link é inválido ou expirou. Solicite um novo.')
      if (url.endsWith('/auth/resend-verification')) return jsonResponse(202, { message: 'ok' })
    })
    renderPage(<VerifyEmailPage />, { path: '/verificar-email' })

    expect(await screen.findByRole('alert')).toHaveTextContent('inválido ou expirou')
    const user = userEvent.setup()
    const resend = screen.getByRole('button', { name: 'Reenviar e-mail de confirmação' })
    expect(resend).toBeDisabled()
    await user.type(screen.getByLabelText('Seu e-mail'), 'joana@example.com')
    await user.click(resend)
    expect(await screen.findByText(/enviamos um novo link/)).toBeInTheDocument()
  })

  it('trata acesso sem token', async () => {
    window.history.replaceState(null, '', '/verificar-email')
    mockFetch(() => undefined)
    renderPage(<VerifyEmailPage />, { path: '/verificar-email' })
    expect(await screen.findByRole('heading', { name: 'Não foi possível confirmar' })).toBeInTheDocument()
  })
})
