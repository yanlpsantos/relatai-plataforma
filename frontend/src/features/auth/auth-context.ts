import { createContext, useContext } from 'react'

import type { CurrentUser } from './types'

export type AuthState =
  | { status: 'loading'; user: null }
  | { status: 'anonymous'; user: null; notice?: string }
  | { status: 'authenticated'; user: CurrentUser }

export type AuthContextValue = AuthState & {
  login: (email: string, password: string) => Promise<void>
  /** Encerra a sessão; `notice` é exibido na tela de login em seguida. */
  logout: (notice?: string) => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth deve ser usado dentro de <AuthProvider>')
  return value
}
