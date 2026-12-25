import { useAuth } from './auth-context'

/** Esconde da interface o que o usuário não pode fazer (a API continua sendo a garantia). */
export function useCan(permission: string): boolean {
  const auth = useAuth()
  return auth.status === 'authenticated' && auth.user.permissions.includes(permission)
}
