import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { setAccessToken } from '@/lib/api'
import { errorResponse, jsonResponse, mockFetch } from '@/test/http'

import { useAuth } from './auth-context'
import { AuthProvider } from './AuthProvider'

const ME = {
  id: 'u1',
  email: 'ana@example.com',
  full_name: 'Ana Souza',
  organization: { id: 'o1', name: 'Organização Demo', slug: 'organizacao-demo' },
  roles: [{ key: 'admin', name: 'Administrador' }],
  permissions: ['report:create'],
}
const TOKEN = { access_token: 'tok', token_type: 'bearer', expires_in: 900 }

function Probe() {
  const auth = useAuth()
  return (
    <div>
      <p>status: {auth.status}</p>
      {auth.status === 'authenticated' && <p>usuário: {auth.user.full_name}</p>}
      <button onClick={() => void auth.login('ana@example.com', 'senha-correta-123')}>entrar</button>
      <button onClick={() => void auth.logout()}>sair</button>
    </div>
  )
}

function renderProvider() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AuthProvider>
        <Probe />
      </AuthProvider>
    </QueryClientProvider>,
  )
}

describe('AuthProvider', () => {
  beforeEach(() => setAccessToken(null))

  it('restaura a sessão a partir do cookie de refresh', async () => {
    mockFetch((url) => {
      if (url.endsWith('/auth/refresh')) return jsonResponse(200, TOKEN)
      if (url.endsWith('/auth/me')) return jsonResponse(200, ME)
    })
    renderProvider()
    expect(await screen.findByText('usuário: Ana Souza')).toBeInTheDocument()
  })

  it('fica anônimo quando não há sessão, e entra/sai pelo contexto', async () => {
    let loggedIn = false
    const fetchMock = mockFetch((url) => {
      if (url.endsWith('/auth/refresh')) return errorResponse(401, 'invalid_session', 'Sessão expirada.')
      if (url.endsWith('/auth/login')) {
        loggedIn = true
        return jsonResponse(200, TOKEN)
      }
      if (url.endsWith('/auth/me')) return loggedIn ? jsonResponse(200, ME) : errorResponse(401, 'x', 'x')
      if (url.endsWith('/auth/logout')) return new Response(null, { status: 204 })
    })
    renderProvider()
    expect(await screen.findByText('status: anonymous')).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'entrar' }))
    expect(await screen.findByText('usuário: Ana Souza')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'sair' }))
    expect(await screen.findByText('status: anonymous')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/auth/logout'))).toBe(true)
  })
})
