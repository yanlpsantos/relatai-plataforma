import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { dataSourceKeys } from '@/features/datasources/hooks'

import {
  createRelationship,
  deleteRelationship,
  discover,
  getCatalog,
  getTable,
  getDatabaseLogos,
  listSchemas,
  updateRelationship,
  updateTable,
} from './api'
import type { RelationshipCreate, RelationshipUpdate, TableUpdate } from './types'

export const catalogKeys = {
  catalog: (sourceId: string) => ['catalog', sourceId] as const,
  table: (sourceId: string, tableId: string) => ['catalog', sourceId, 'table', tableId] as const,
  schemas: (sourceId: string) => ['catalog', sourceId, 'schemas'] as const,
  logos: (sourceId: string) => ['catalog', sourceId, 'logos'] as const,
}

/** As logos das empresas do banco do relatório: o RelatAI acha a tabela e busca as imagens. */
export function useDatabaseLogos(sourceId: string | null) {
  return useQuery({
    queryKey: catalogKeys.logos(sourceId ?? ''),
    queryFn: () => getDatabaseLogos(sourceId ?? ''),
    enabled: Boolean(sourceId),
    staleTime: 5 * 60_000,
    retry: false,
  })
}

export function useCatalog(sourceId: string) {
  return useQuery({ queryKey: catalogKeys.catalog(sourceId), queryFn: () => getCatalog(sourceId) })
}

export function useCatalogTable(sourceId: string, tableId: string, enabled = true) {
  return useQuery({
    queryKey: catalogKeys.table(sourceId, tableId),
    queryFn: () => getTable(sourceId, tableId),
    enabled: enabled && Boolean(tableId),
  })
}

/** Consulta o banco do cliente: só quando o painel de descoberta está aberto, sem repetir sozinha. */
export function useSchemas(sourceId: string, enabled: boolean) {
  return useQuery({
    queryKey: catalogKeys.schemas(sourceId),
    queryFn: () => listSchemas(sourceId),
    enabled,
    retry: false,
    staleTime: 60_000,
  })
}

export function useDiscover(sourceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { schemas: string[]; include_views: boolean }) => discover(sourceId, body),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['catalog', sourceId] }),
        queryClient.invalidateQueries({ queryKey: dataSourceKeys.all }),
      ])
    },
  })
}

/** Ajusta nomes, descrições e "usar nos relatórios" de uma tabela e dos campos dela. */
export function useUpdateTable(sourceId: string, tableId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TableUpdate) => updateTable(sourceId, tableId, body),
    onSuccess: async (table) => {
      queryClient.setQueryData(catalogKeys.table(sourceId, tableId), table)
      await queryClient.invalidateQueries({ queryKey: catalogKeys.catalog(sourceId), exact: true })
    },
  })
}

/** Uma ligação aparece nas duas tabelas: depois de mudar, recarrega o catálogo da fonte. */
function useRefreshCatalog(sourceId: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: ['catalog', sourceId] })
}

export function useCreateRelationship(sourceId: string) {
  const refresh = useRefreshCatalog(sourceId)
  return useMutation({
    mutationFn: (body: RelationshipCreate) => createRelationship(sourceId, body),
    onSuccess: refresh,
  })
}

export function useUpdateRelationship(sourceId: string, id: string) {
  const refresh = useRefreshCatalog(sourceId)
  return useMutation({
    mutationFn: (body: RelationshipUpdate) => updateRelationship(sourceId, id, body),
    onSuccess: refresh,
  })
}

export function useDeleteRelationship(sourceId: string, id: string) {
  const refresh = useRefreshCatalog(sourceId)
  return useMutation({ mutationFn: () => deleteRelationship(sourceId, id), onSuccess: refresh })
}
