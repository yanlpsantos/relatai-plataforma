import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'

import type { Issue } from './types'

interface RunProblem {
  message: string
  variant: 'error' | 'warning'
  /** Problemas de cada pergunta (pela chave). */
  fields: Record<string, string>
  /** Problemas do documento (pré-visualização de relatório com erros). */
  issues: string[]
}

/** Mensagem do erro ao rodar e, nas respostas com problema, o erro de cada pergunta. */
export function runError(error: unknown): RunProblem {
  const problem: RunProblem = { message: authErrorMessage(error), variant: 'error', fields: {}, issues: [] }
  if (!(error instanceof ApiError)) return problem
  const details = Array.isArray(error.details) ? (error.details as Issue[]) : []
  if (error.code === 'invalid_parameters') {
    for (const issue of details) problem.fields[issue.path.replace(/^values\./, '')] ??= issue.message
    return { ...problem, message: 'Algumas respostas têm problemas. Confira os campos acima.' }
  }
  if (error.code === 'invalid_definition') {
    return { ...problem, message: 'O relatório tem problemas:', issues: details.map((i) => i.message) }
  }
  if (error.code === 'needs_adjustment') return { ...problem, message: error.message, variant: 'warning' }
  if (error.status < 500) return { ...problem, message: error.message }
  return problem
}
