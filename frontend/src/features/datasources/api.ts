import { apiRequest } from '@/lib/api'

import type { ConnectionInput, ConnectionTest, ConnectorKind, DataSource, DataSourceWithTest } from './types'

export const listKinds = () => apiRequest<ConnectorKind[]>('/datasources/kinds')
export const listDataSources = () => apiRequest<DataSource[]>('/datasources')
export const getDataSource = (id: string) => apiRequest<DataSource>(`/datasources/${id}`)

export const createDataSource = (input: ConnectionInput & { name: string; password: string }) =>
  apiRequest<DataSourceWithTest>('/datasources', { method: 'POST', body: input })

export const updateDataSource = (id: string, input: ConnectionInput & { name: string; password?: string }) =>
  apiRequest<DataSourceWithTest>(`/datasources/${id}`, { method: 'PUT', body: input })

export const deleteDataSource = (id: string) => apiRequest<void>(`/datasources/${id}`, { method: 'DELETE' })

export const testSavedDataSource = (id: string) =>
  apiRequest<DataSourceWithTest>(`/datasources/${id}/test`, { method: 'POST' })

/** Testa os dados do formulário sem salvar. Sem senha + `data_source_id`: usa a senha guardada. */
export const testDraftConnection = (input: ConnectionInput & { password?: string; data_source_id?: string }) =>
  apiRequest<ConnectionTest>('/datasources/test', { method: 'POST', body: input })
