import { ApiError } from '@/lib/api'

/** Mensagem amigável para erros das telas de acesso. */
export function authErrorMessage(error: unknown, fallback = 'Não foi possível concluir agora. Tente novamente em instantes.'): string {
  if (error instanceof ApiError) {
    if (error.status === 422) return 'Verifique os campos preenchidos.'
    if (error.status < 500) return error.message
  }
  return fallback
}
