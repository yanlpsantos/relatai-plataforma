import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { AuthContext, type AuthContextValue, type AuthState } from './auth-context'
import { RequireAuth } from './RequireAuth'

function LoginProbe() {
  return <p>Tela de login</p>
}

function renderAt(path: string, state: AuthState) {
  const value = { ...state, login: vi.fn(), logout: vi.fn() } as AuthContextValue
  render(
    <AuthContext.Provider value={value}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<LoginProbe />} />
          <Route element={<RequireAuth />}>
            <Route path="/relatorios" element={<p>Conteúdo protegido</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  )
}

describe('RequireAuth', () => {
  it('redireciona anônimos para o login', () => {
    renderAt('/relatorios?pagina=2', { status: 'anonymous', user: null })
    expect(screen.getByText('Tela de login')).toBeInTheDocument()
  })

  it('mostra carregamento enquanto a sessão é restaurada', () => {
    renderAt('/relatorios', { status: 'loading', user: null })
    expect(screen.getByRole('status')).toHaveTextContent('Carregando sessão')
  })

  it('renderiza a rota para usuários autenticados', () => {
    renderAt('/relatorios', {
      status: 'authenticated',
      user: {
        id: '1',
        email: 'a@example.com',
        full_name: 'Ana',
        organization: { id: 'o', name: 'Org', slug: 'org' },
        roles: [],
        permissions: [],
      },
    })
    expect(screen.getByText('Conteúdo protegido')).toBeInTheDocument()
  })
})
