import { useQuery } from '@tanstack/react-query'

import {
  compareVersions,
  getQuestions,
  getReport,
  listCategories,
  listReports,
  listVersions,
} from './api'

export const reportKeys = {
  all: ['reports'] as const,
  lists: ['reports', 'list'] as const,
  categories: ['reports', 'categories'] as const,
  list: ['reports', 'list'] as const,
  detail: (id: string) => ['reports', id] as const,
  version: (id: string, version: number) => ['reports', id, 'version', version] as const,
  questions: (id: string, version?: number) => ['reports', id, 'questions', version ?? 'current'] as const,
  versions: (id: string) => ['reports', id, 'versions'] as const,
  compare: (id: string, from: number, to: number) => ['reports', id, 'compare', from, to] as const,
}

export function useReports(enabled = true) {
  return useQuery({ queryKey: reportKeys.list, queryFn: listReports, enabled })
}

/** Categorias na ordem do menu (usadas no menu lateral, na lista e no editor). */
export function useCategories(enabled = true) {
  return useQuery({ queryKey: reportKeys.categories, queryFn: listCategories, enabled })
}

export function useReport(id: string) {
  return useQuery({ queryKey: reportKeys.detail(id), queryFn: () => getReport(id) })
}

/** Uma versão anterior (as versões nunca mudam depois de salvas). */
export function useReportVersion(id: string, version: number | null) {
  return useQuery({
    queryKey: reportKeys.version(id, version ?? 0),
    queryFn: () => getReport(id, version ?? undefined),
    enabled: version !== null,
  })
}

export function useQuestions(id: string, version?: number) {
  return useQuery({ queryKey: reportKeys.questions(id, version), queryFn: () => getQuestions(id, version), enabled: Boolean(id) })
}

export function useVersions(id: string) {
  return useQuery({ queryKey: reportKeys.versions(id), queryFn: () => listVersions(id) })
}

export function useComparison(id: string, from: number, to: number) {
  return useQuery({
    queryKey: reportKeys.compare(id, from, to),
    queryFn: () => compareVersions(id, from, to),
    staleTime: Infinity, // versões salvas não mudam
  })
}

