import { apiFetch, apiRequest } from '@/lib/api'
import { attachmentName } from '@/lib/download'

import { postWithProgress, type OnProgress } from './progress'
import type {
  CategoriesOverview,
  Comparison,
  GeneratedSql,
  Issue,
  LookupPage,
  Question,
  ReportDetail,
  ReportSummary,
  RunInput,
  VersionInfo,
} from './types'

type Document = Record<string, unknown>

export const listReports = () => apiRequest<ReportSummary[]>('/reports')

const atVersion = (version?: number) => (version ? `?version=${version}` : '')

/** A versão atual ou, com `version`, uma anterior (conferida contra o catálogo de agora). */
export const getReport = (id: string, version?: number) => apiRequest<ReportDetail>(`/reports/${id}${atVersion(version)}`)

export const getQuestions = (id: string, version?: number) =>
  apiRequest<Question[]>(`/reports/${id}/parameters${atVersion(version)}`)

/** Roda o relatório salvo; com `onProgress`, avisa o andamento real enquanto gera. */
export const runReport = (id: string, input: RunInput, onProgress?: OnProgress, signal?: AbortSignal) =>
  postWithProgress(`/reports/${id}/run`, input, onProgress, signal)

export interface SavedReport extends ReportDetail {
  /** Salvar sem nenhuma mudança não cria versão. */
  saved: boolean | null
}

export const createReport = (body: {
  /** Sem código: o próximo livre. */
  code?: number | null
  name: string
  description?: string | null
  category_id?: string | null
  definition: Document
  note?: string | null
}) =>
  apiRequest<SavedReport>('/reports', { method: 'POST', body })

/** Versão nova. `base_version` desatualizada → 409 `version_conflict`. */
export const saveReport = (id: string, body: { definition: Document; base_version: number; note?: string | null }) =>
  apiRequest<SavedReport>(`/reports/${id}/versions`, { method: 'POST', body })

/** Código, nome, descrição e categoria (`category_id: null` = “Sem categoria”); só o que for enviado muda. */
export const renameReport = (
  id: string,
  body: { code?: number; name?: string; description?: string | null; category_id?: string | null },
) =>
  apiRequest<ReportDetail>(`/reports/${id}`, { method: 'PATCH', body })

export type ExportKind = 'pdf' | 'excel'

export interface ExportedFile {
  blob: Blob
  filename: string
  /** Quando cortou no limite do formato: registros que vieram e que existiam. */
  cut: { shown: number; total: number } | null
}

/** O relatório salvo em arquivo, com as respostas da tela: PDF (até 5.000 registros por tabela)
 *  ou Excel (até 50.000, uma aba só com as colunas e os registros). */
export async function exportReport(id: string, kind: ExportKind, input: RunInput): Promise<ExportedFile> {
  const response = await apiFetch(`/reports/${id}/export/${kind}`, { method: 'POST', body: input })
  const fallback = kind === 'pdf' ? 'relatorio.pdf' : 'relatorio.xlsx'
  const [shown, total] = (response.headers.get('X-Export-Truncated') ?? '').split('/').map(Number)
  return {
    blob: await response.blob(),
    filename: attachmentName(response.headers.get('Content-Disposition'), fallback),
    cut: shown && total ? { shown, total } : null,
  }
}

/** O código sugerido para um relatório novo na pasta (o próximo livre dela). */
export const nextReportCode = (categoryId: string) =>
  apiRequest<{ code: number }>(`/reports/next-code?category=${categoryId}`)

/** Perguntas de um documento ainda não salvo, com os padrões de hoje. */
/** A lupa no relatório salvo (quem roda o relatório). */
export const lookupSaved = (id: string, key: string, search: string, offset: number, version?: number) =>
  apiRequest<LookupPage>(`/reports/${id}/parameters/${encodeURIComponent(key)}/lookup`, {
    method: 'POST',
    body: { search, offset, ...(version ? { version } : {}) },
  })

/** A lupa na prévia do editor (documento ainda não salvo). */
export const lookupPreview = (definition: Document, key: string, search: string, offset: number) =>
  apiRequest<LookupPage>('/reports/parameters/lookup', { method: 'POST', body: { definition, key, search, offset } })

export const previewQuestions = (definition: Document) =>
  apiRequest<{ valid: boolean; parameters: Question[] }>('/reports/parameters', { method: 'POST', body: { definition } })

/** O SQL que o documento gera em cada banco, sem executar (modo desenvolvedor, `query:debug`). */
export const generatedSql = (definition: Document) =>
  apiRequest<GeneratedSql[]>('/reports/sql', { method: 'POST', body: definition })

/** Pré-visualização com dados reais de um documento ainda não salvo. */
export const previewReport = (definition: Document, input: RunInput, onProgress?: OnProgress, signal?: AbortSignal) =>
  postWithProgress('/reports/preview', { definition, ...input }, onProgress, signal)

/** Versões, da mais nova para a mais antiga. */
export const listVersions = (id: string) => apiRequest<VersionInfo[]>(`/reports/${id}/versions`)

/** O que mudou da versão `from` para a `to`. */
export const compareVersions = (id: string, from: number, to: number) =>
  apiRequest<Comparison>(`/reports/${id}/compare?from=${from}&to=${to}`)

/** Cria uma versão nova igual à `version` (nada se perde). `base_version` desatualizada → 409. */
export const restoreVersion = (id: string, body: { version: number; base_version: number; note?: string | null }) =>
  apiRequest<SavedReport>(`/reports/${id}/restore`, { method: 'POST', body })

/** Confere um documento (ainda não salvo) contra o catálogo: erros e avisos com o lugar. */
export const validateDefinition = (definition: Document) =>
  apiRequest<{ valid: boolean; errors: Issue[]; warnings: Issue[] }>('/reports/validate', { method: 'POST', body: definition })

// --- Categorias -------------------------------------------------------------------------------

export const listCategories = () => apiRequest<CategoriesOverview>('/report-categories')

/** Com `parentId`: uma subcategoria dessa categoria. */
export const createCategory = (name: string, parentId: string | null = null) =>
  apiRequest<CategoriesOverview>('/report-categories', { method: 'POST', body: { name, parent_id: parentId } })

export const renameCategory = (id: string, name: string) =>
  apiRequest<CategoriesOverview>(`/report-categories/${id}`, { method: 'PATCH', body: { name } })

/** Todas as irmãs na nova ordem: as categorias ou, com `parentId`, as subcategorias dela. */
export const reorderCategories = (ids: string[], parentId: string | null = null) =>
  apiRequest<CategoriesOverview>('/report-categories/order', { method: 'PUT', body: { ids, parent_id: parentId } })

/** Antes de remover: quantos relatórios mudam de pasta e quantos recebem outro código. */
export const categoryRemoval = (id: string) =>
  apiRequest<{ reports: number }>(`/report-categories/${id}/removal`)

/** Nada é apagado: os de uma subcategoria sobem para a categoria; os de uma categoria ficam sem. */
export const removeCategory = (id: string) => apiRequest<CategoriesOverview>(`/report-categories/${id}`, { method: 'DELETE' })

export const moveReport = (id: string, categoryId: string) => renameReport(id, { category_id: categoryId })
