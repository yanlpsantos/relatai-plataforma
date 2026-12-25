import { Navigate, Outlet } from 'react-router'

import { FullPageSpinner } from '@/components/ui/spinner'

import { useAuth } from './auth-context'

export function RequireAuth() {
  const auth = useAuth()

  if (auth.status === 'loading') return <FullPageSpinner label="Carregando sessão…" />
  // Sem sessão vai para o login; depois de entrar, a pessoa cai sempre na tela inicial.
  if (auth.status === 'anonymous') return <Navigate to="/login" replace />
  return <Outlet />
}
