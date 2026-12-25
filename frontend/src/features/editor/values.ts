import { useQuery } from '@tanstack/react-query'

import { getColumnValues } from '@/features/catalog/api'
import { convertDraft, initialDraft } from '@/features/reports/answers'
import type { Question } from '@/features/reports/types'

import type { FieldType, Scalar } from './filters'

function question(type: FieldType, label: string, value: Scalar | null = null): Question {
  return { key: 'v', label, type, required: false, multiple: false, options: null, default: value }
}

/** Texto da tela (formato brasileiro) → valor do documento; null em branco, undefined se inválido. */
export function parseValue(type: FieldType, text: string): Scalar | null | undefined {
  const converted = convertDraft(question(type, ''), text)
  if (converted === undefined) return null
  if ('error' in converted) return undefined
  // Filtros com número decimal são números no documento (a API recusa texto).
  return type === 'decimal' ? Number(converted.value) : (converted.value as Scalar)
}

export function displayValue(type: FieldType, value: Scalar | null | undefined): string {
  if (value === null || value === undefined) return ''
  const draft = initialDraft(question(type, '', value))
  return Array.isArray(draft) ? '' : draft
}

/** Valores do campo no banco: a lista fica 5 minutos na memória (cada busca vai à auditoria). */
export function useColumnValues(sourceId: string, columnId: string | null, enabled = true) {
  return useQuery({
    queryKey: ['column-values', sourceId, columnId],
    queryFn: () => getColumnValues(sourceId, columnId!),
    enabled: enabled && Boolean(columnId),
    staleTime: 5 * 60 * 1000,
    retry: false,
  })
}
