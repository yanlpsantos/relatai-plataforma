import { useQueries } from '@tanstack/react-query'
import { useCallback, useMemo } from 'react'

import { getTable } from '@/features/catalog/api'
import { catalogKeys, useCatalog } from '@/features/catalog/hooks'
import type { TableDetail, TableSummary } from '@/features/catalog/types'

import type { TableRef } from './definition'
import { refId, type TableLookup } from './resolve'

/** Tabelas do catálogo pelo nome técnico ("hr.employees" → resumo com o id). */
export function useCatalogIndex(sourceId: string) {
  const catalog = useCatalog(sourceId)
  const index = useMemo(() => {
    const map = new Map<string, TableSummary>()
    for (const table of catalog.data?.tables ?? []) map.set(`${table.schema_name}.${table.name}`, table)
    return map
  }, [catalog.data])
  return { catalog, index }
}

/** Carrega o detalhe (campos e ligações) das tabelas pedidas e devolve a consulta por nome. */
export function useTableLookup(sourceId: string, refs: TableRef[]) {
  const { catalog, index } = useCatalogIndex(sourceId)
  const ids = [...new Set(refs.map((ref) => index.get(refId(ref))?.id).filter((id): id is string => Boolean(id)))]
  const results = useQueries({
    queries: ids.map((id) => ({ queryKey: catalogKeys.table(sourceId, id), queryFn: () => getTable(sourceId, id) })),
  })
  const details = results.map((r) => r.data).filter((d): d is TableDetail => Boolean(d))
  const signature = results.map((r) => r.dataUpdatedAt).join()
  const byRef = useMemo(() => {
    const map = new Map<string, TableDetail>()
    for (const detail of details) map.set(`${detail.schema_name}.${detail.name}`, detail)
    return map
    // Os objetos mudam a cada render; a assinatura muda quando o conteúdo muda.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature])
  const lookup: TableLookup = useCallback((ref) => byRef.get(refId(ref)), [byRef])
  return {
    lookup,
    index,
    loading: catalog.isPending || results.some((r) => r.isPending),
    error: catalog.error ?? results.find((r) => r.error)?.error ?? null,
  }
}
