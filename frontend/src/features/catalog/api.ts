import { apiRequest } from '@/lib/api'

import type {
  Catalog,
  DecideResult,
  Discovery,
  Relationship,
  RelationshipCreate,
  RelationshipUpdate,
  SchemaSummary,
  Study,
  StudyState,
  TableDetail,
  TableSuggestions,
  TableUpdate,
} from './types'

const base = (sourceId: string) => `/datasources/${sourceId}`

export const listSchemas = (sourceId: string) => apiRequest<SchemaSummary[]>(`${base(sourceId)}/schemas`)

export const discover = (sourceId: string, body: { schemas: string[]; include_views: boolean }) =>
  apiRequest<Discovery>(`${base(sourceId)}/discover`, { method: 'POST', body })

export const getCatalog = (sourceId: string) => apiRequest<Catalog>(`${base(sourceId)}/catalog`)

export const getTable = (sourceId: string, tableId: string) =>
  apiRequest<TableDetail>(`${base(sourceId)}/catalog/tables/${tableId}`)

export const updateTable = (sourceId: string, tableId: string, body: TableUpdate) =>
  apiRequest<TableDetail>(`${base(sourceId)}/catalog/tables/${tableId}`, { method: 'PATCH', body })

export const createRelationship = (sourceId: string, body: RelationshipCreate) =>
  apiRequest<Relationship>(`${base(sourceId)}/catalog/relationships`, { method: 'POST', body })

export const updateRelationship = (sourceId: string, id: string, body: RelationshipUpdate) =>
  apiRequest<Relationship>(`${base(sourceId)}/catalog/relationships/${id}`, { method: 'PATCH', body })

export const deleteRelationship = (sourceId: string, id: string) =>
  apiRequest<void>(`${base(sourceId)}/catalog/relationships/${id}`, { method: 'DELETE' })

/** Valores distintos de um campo (texto ou número inteiro), até 500. Consulta o banco e é auditado. */
export const getColumnValues = (sourceId: string, columnId: string) =>
  apiRequest<{ values: (string | number)[]; truncated: boolean }>(`${base(sourceId)}/catalog/columns/${columnId}/values`)

/** Estudar o banco com a IA: o último estudo e quantas tabelas seriam estudadas (com o começo de nome). */
export const getStudyState = (sourceId: string, prefix = '') =>
  apiRequest<StudyState>(`${base(sourceId)}/catalog/study${prefix ? `?prefix=${encodeURIComponent(prefix)}` : ''}`)

export const startStudy = (sourceId: string, prefix: string) =>
  apiRequest<Study>(`${base(sourceId)}/catalog/study`, { method: 'POST', body: { prefix: prefix || null } })

export const getSuggestions = (sourceId: string, studyId: string) =>
  apiRequest<TableSuggestions[]>(`${base(sourceId)}/catalog/study/${studyId}/suggestions`)

export const decideSuggestions = (sourceId: string, studyId: string, body: { accept: string[]; reject: string[] }) =>
  apiRequest<DecideResult>(`${base(sourceId)}/catalog/study/${studyId}/decide`, { method: 'POST', body })

/** As logos das empresas deste banco achadas e buscadas pelo RelatAI. */
export interface DatabaseLogos {
  /** De onde vêm (ex.: "erp.cad_logo"); null = o banco não tem uma tabela de logo. */
  origin: string | null
  problem: string | null
  logos: { key: string; label: string; image_id: string }[]
}

export const getDatabaseLogos = (sourceId: string) => apiRequest<DatabaseLogos>(`${base(sourceId)}/logos`)
