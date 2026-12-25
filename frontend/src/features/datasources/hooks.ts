import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { deleteDataSource, getDataSource, listDataSources, listKinds, testSavedDataSource } from './api'

export const dataSourceKeys = {
  all: ['datasources'] as const,
  detail: (id: string) => ['datasources', id] as const,
  kinds: ['datasources', 'kinds'] as const,
}

export function useDataSources(enabled = true) {
  return useQuery({ queryKey: dataSourceKeys.all, queryFn: listDataSources, enabled })
}

export function useDataSource(id: string | undefined) {
  return useQuery({
    queryKey: dataSourceKeys.detail(id ?? ''),
    queryFn: () => getDataSource(id!),
    enabled: Boolean(id),
  })
}

export function useConnectorKinds() {
  return useQuery({ queryKey: dataSourceKeys.kinds, queryFn: listKinds, staleTime: Infinity })
}

export function useTestSavedDataSource() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: testSavedDataSource,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: dataSourceKeys.all }),
  })
}

export function useDeleteDataSource() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: deleteDataSource,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: dataSourceKeys.all }),
  })
}
