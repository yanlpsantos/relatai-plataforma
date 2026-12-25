import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { vi } from 'vitest'

import { AuthContext, type AuthContextValue } from '@/features/auth/auth-context'

/** Mostra a rota atual e o state recebido, para asserções de navegação. */
function LocationProbe() {
  const location = useLocation()
  return <p data-testid="location">{location.pathname + ' ' + JSON.stringify(location.state ?? null)}</p>
}

export function anonymousAuth(overrides: Partial<AuthContextValue> = {}): AuthContextValue {
  return {
    status: 'anonymous',
    user: null,
    login: vi.fn().mockResolvedValue(undefined),
    logout: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  } as AuthContextValue
}

export function authenticatedAuth(permissions: string[] = []): AuthContextValue {
  return {
    status: 'authenticated',
    user: {
      id: 'u1',
      email: 'ana@example.com',
      full_name: 'Ana Souza',
      organization: { id: 'o1', name: 'Empresa Exemplo', slug: 'empresa-exemplo' },
      roles: [{ key: 'admin', name: 'Administrador' }],
      permissions,
    },
    login: vi.fn(),
    logout: vi.fn().mockResolvedValue(undefined),
  }
}

export function renderPage(
  element: ReactElement,
  { path, url, state, auth = anonymousAuth() }: { path: string; url?: string; state?: unknown; auth?: AuthContextValue },
) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const [pathname = path, search] = (url ?? path).split('?')
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <MemoryRouter initialEntries={[{ pathname, search: search ? `?${search}` : '', state }]}>
          <Routes>
            <Route path={path} element={element} />
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
  return { auth, queryClient }
}
