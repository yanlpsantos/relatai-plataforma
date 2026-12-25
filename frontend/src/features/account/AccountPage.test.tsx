import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AuthContextValue } from '@/features/auth/auth-context'
import { getAccessToken, setAccessToken } from '@/lib/api'
import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { renderPage } from '@/test/render'

import { AccountPage } from './AccountPage'

function authenticated(): AuthContextValue {
  return {
    status: 'authenticated',
    user: {
      id: 'u1',
      email: 'ana@example.com',
      full_name: 'Ana Souza',
      organization: { id: 'o1', name: 'Empresa Exemplo', slug: 'empresa-exemplo' },
      roles: [{ key: 'admin', name: 'Administrador' }],
      permissions: [],
    },
    login: vi.fn(),
    logout: vi.fn().mockResolvedValue(undefined),
  }
}

async function fillPasswordForm(current: string, next: string, confirm = next) {
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Alterar senha' }))
  await user.type(screen.getByLabelText('Senha atual'), current)
  await user.type(screen.getByLabelText('Nova senha'), next)
  await user.type(screen.getByLabelText('Confirme a nova senha'), confirm)
  await user.click(screen.getByRole('button', { name: 'Salvar nova senha' }))
}

describe('AccountPage', () => {
  beforeEach(() => {
    setAccessToken('token-antigo')
    window.localStorage.clear()
    document.documentElement.classList.remove('dark')
  })

  it('troca entre claro e escuro, na hora, e lembra a escolha', async () => {
    const user = userEvent.setup()
    renderPage(<AccountPage />, { path: '/conta', auth: authenticated() })

    const group = screen.getByRole('radiogroup', { name: 'Aparência' })
    expect(screen.getByRole('radio', { name: 'Claro' })).toHaveAttribute('aria-checked', 'true')
    expect(group).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: 'Escuro' }))
    expect(document.documentElement).toHaveClass('dark')
    expect(window.localStorage.getItem('relatai:theme')).toBe('dark')
    expect(screen.getByRole('radio', { name: 'Escuro' })).toHaveAttribute('aria-checked', 'true')

    await user.click(screen.getByRole('radio', { name: 'Claro' }))
    expect(document.documentElement).not.toHaveClass('dark')
    expect(window.localStorage.getItem('relatai:theme')).toBe('light')
    expect(screen.getAllByRole('radio')).toHaveLength(2)
  })

  it('mostra os dados da conta; a troca de senha fica fechada e a senha atual nunca vem preenchida', async () => {
    renderPage(<AccountPage />, { path: '/conta', auth: authenticated() })
    expect(screen.getByText('Ana Souza')).toBeInTheDocument()
    expect(screen.getByText('Empresa Exemplo')).toBeInTheDocument()
    expect(screen.getByText('Administrador')).toBeInTheDocument()
    expect(screen.queryByLabelText('Senha atual')).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Alterar senha' }))
    const current = screen.getByLabelText('Senha atual')
    expect(current).toHaveValue('')
    expect(current).toHaveAttribute('autocomplete', 'off')
    expect(current).toHaveAttribute('readonly')
    expect(document.querySelector('input[autocomplete="username"]')).toBeNull()
  })

  it('troca a senha e passa a usar a nova sessão', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/password/change')
        ? jsonResponse(200, { access_token: 'token-novo', token_type: 'bearer', expires_in: 900 })
        : undefined,
    )
    renderPage(<AccountPage />, { path: '/conta', auth: authenticated() })

    await fillPasswordForm('senha atual correta', 'outra frase bem comprida')

    expect(await screen.findByText(/Senha alterada/)).toBeInTheDocument()
    expect(getAccessToken()).toBe('token-novo')
    // O formulário fecha e some com o que foi digitado.
    expect(screen.queryByLabelText('Senha atual')).not.toBeInTheDocument()
  })

  it('aponta erro na senha atual', async () => {
    mockFetch((url) =>
      url.endsWith('/auth/password/change')
        ? errorResponse(400, 'invalid_current_password', 'A senha atual está incorreta.')
        : undefined,
    )
    renderPage(<AccountPage />, { path: '/conta', auth: authenticated() })
    await fillPasswordForm('senha errada', 'outra frase bem comprida')

    expect(await screen.findByText('A senha atual está incorreta.')).toBeInTheDocument()
    expect(screen.getByLabelText('Senha atual')).toHaveAttribute('aria-invalid', 'true')
  })

  it('encerra todas as sessões após confirmação', async () => {
    const fetchMock = mockFetch((url) =>
      url.endsWith('/auth/sessions/revoke-all') ? new Response(null, { status: 204 }) : undefined,
    )
    const auth = authenticated()
    renderPage(<AccountPage />, { path: '/conta', auth })
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Encerrar todas as sessões' }))
    expect(fetchMock).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Sim, encerrar' }))

    expect(fetchMock).toHaveBeenCalledOnce()
    expect(auth.logout).toHaveBeenCalledWith('Todas as sessões foram encerradas. Entre novamente.')
  })

  it('sai da conta por aqui', async () => {
    const auth = authenticated()
    renderPage(<AccountPage />, { path: '/conta', auth })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Sair' }))
    expect(auth.logout).toHaveBeenCalledOnce()
  })
})
