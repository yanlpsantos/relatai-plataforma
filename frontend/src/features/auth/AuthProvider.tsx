import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { onSessionExpired, refreshAccessToken, setAccessToken } from '@/lib/api'

import * as authApi from './api'
import { AuthContext, type AuthContextValue, type AuthState } from './auth-context'

const ANONYMOUS: AuthState = { status: 'anonymous', user: null }

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [state, setState] = useState<AuthState>({ status: 'loading', user: null })

  // Restaura a sessão ao carregar a página: o access token não sobrevive a um reload, o cookie
  // de refresh sim.
  useEffect(() => {
    let cancelled = false
    async function restore() {
      const token = await refreshAccessToken()
      if (!token) {
        if (!cancelled) setState(ANONYMOUS)
        return
      }
      try {
        const user = await authApi.fetchCurrentUser()
        if (!cancelled) setState({ status: 'authenticated', user })
      } catch {
        if (!cancelled) setState(ANONYMOUS)
      }
    }
    void restore()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    onSessionExpired(() => {
      setAccessToken(null)
      queryClient.clear()
      setState({ status: 'anonymous', user: null, notice: 'Sua sessão expirou. Entre novamente.' })
    })
    return () => onSessionExpired(null)
  }, [queryClient])

  const login = useCallback(async (email: string, password: string) => {
    await authApi.login(email, password)
    const user = await authApi.fetchCurrentUser()
    setState({ status: 'authenticated', user })
  }, [])

  const logout = useCallback(
    async (notice?: string) => {
      try {
        await authApi.logout()
      } finally {
        queryClient.clear()
        setState({ status: 'anonymous', user: null, notice })
      }
    },
    [queryClient],
  )

  const value = useMemo<AuthContextValue>(() => ({ ...state, login, logout }), [state, login, logout])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
