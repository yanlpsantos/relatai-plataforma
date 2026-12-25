import { ApiError, apiFetch } from '@/lib/api'

import type { BlockOut, RenderedReport, TableItem } from './types'

/**
 * Andamento real da geração do relatório (ver `backend/app/reports/progress.py`): o servidor
 * manda, linha a linha, cada etapa e, no fim, o relatório pronto (ou o erro). Relatório grande
 * chega em partes: o esqueleto e depois os registros em blocos (“Recebendo os registros”).
 * As linhas das tabelas vêm enxutas (só os textos das células) e são desdobradas aqui.
 */
export type Stage = 'checking' | 'counting' | 'reading' | 'totals' | 'building' | 'receiving'

export interface Progress {
  stage: Stage
  percent: number
  /** Conjunto de dados da vez (1, 2, …) e quantos são. */
  dataset: number
  datasets: number
  /** Leitura (e recebimento): linhas de quantas. */
  done: number | null
  total: number | null
  /** Registros que atendem aos filtros (conhecido depois de contar). */
  records: number | null
}

export type OnProgress = (progress: Progress) => void

type Region = 'header' | 'body' | 'footer'
type CompactItem = string[] | (Omit<Extract<TableItem, { type: 'group' }>, 'items'> & { items: CompactItem[] })

interface PartRef {
  region: Region
  index: number
  rows: number
}

type Line =
  | ({ type: 'progress' } & Progress)
  | { type: 'result'; report: RenderedReport; parts?: PartRef[] }
  | ({ type: 'part'; region: Region; index: number; rows: number } & ({ items: CompactItem[] } | { records: unknown[] }))
  | { type: 'done' }
  | { type: 'error'; status: number; error: { code?: string; message?: string; details?: unknown; request_id?: string | null } }

/** Recebendo as partes: de 85% a 100% da barra, conforme os registros chegam. */
const RECEIVING_FROM = 85

/** Linhas enxutas (lista de textos) de volta ao formato do relatório pronto. */
function expand(items: (CompactItem | TableItem)[]): TableItem[] {
  return items.map((item): TableItem => {
    if (Array.isArray(item)) return { type: 'row', cells: item.map((text) => ({ text, value: null })) }
    if (item.type === 'group') return { ...item, items: expand(item.items) }
    return item
  })
}

function expandTables(blocks: BlockOut[]): void {
  for (const block of blocks) {
    if (block.type === 'data_table') block.items = expand(block.items as (CompactItem | TableItem)[])
  }
}

function apiError(line: Extract<Line, { type: 'error' }>): ApiError {
  const { code = 'http_error', message = 'Não foi possível gerar o relatório.', details, request_id } = line.error
  return new ApiError(line.status, code, message, details, request_id)
}

/** Junta as linhas do servidor: devolve o relatório quando estiver completo. */
class Assembler {
  private report: RenderedReport | null = null
  private expected = 0
  private received = 0

  constructor(private readonly onProgress: OnProgress) {}

  take(line: Line): RenderedReport | null {
    switch (line.type) {
      case 'progress':
        this.onProgress(line)
        return null
      case 'error':
        throw apiError(line)
      case 'result':
        this.report = line.report
        if (!line.parts?.length) return this.finish()
        this.expected = line.parts.reduce((sum, part) => sum + part.rows, 0)
        this.receiving()
        return null
      case 'part': {
        const block = this.report?.[line.region][line.index]
        if (block?.type === 'data_table' && 'items' in line) block.items.push(...(line.items as unknown as TableItem[]))
        if (block?.type === 'record_section' && 'records' in line) block.records.push(...(line.records as never[]))
        this.received += line.rows
        this.receiving()
        return null
      }
      case 'done':
        return this.finish()
    }
  }

  private receiving() {
    const fraction = this.expected ? this.received / this.expected : 0
    this.onProgress({
      stage: 'receiving',
      percent: Math.floor(RECEIVING_FROM + (100 - RECEIVING_FROM - 1) * fraction),
      dataset: 1,
      datasets: 1,
      done: this.received,
      total: this.expected,
      records: null,
    })
  }

  private finish(): RenderedReport | null {
    const report = this.report
    if (!report) return null
    for (const region of ['header', 'body', 'footer'] as const) expandTables(report[region] ?? [])
    return report
  }
}

/** POST que devolve o relatório, avisando o andamento enquanto o servidor trabalha. */
export async function postWithProgress(
  path: string,
  body: unknown,
  onProgress?: OnProgress,
  signal?: AbortSignal,
): Promise<RenderedReport> {
  const response = await apiFetch(path, {
    method: 'POST',
    body,
    signal,
    headers: onProgress ? { Accept: 'application/x-ndjson' } : {},
  })
  if (!onProgress || !response.body || !response.headers.get('Content-Type')?.includes('ndjson')) {
    return (await response.json()) as RenderedReport
  }
  const assembler = new Assembler(onProgress)
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  // Cancelado no meio: para de ler já (o servidor percebe a conexão fechada).
  signal?.addEventListener('abort', () => void reader.cancel(), { once: true })
  let pending = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (signal?.aborted) throw new DOMException('Geração cancelada.', 'AbortError')
    pending += value ?? ''
    const lines = pending.split('\n')
    pending = done ? '' : (lines.pop() ?? '')
    for (const text of lines) {
      if (!text.trim()) continue
      const report = assembler.take(JSON.parse(text) as Line)
      if (report) {
        void reader.cancel()
        return report
      }
    }
    if (done) break
  }
  throw new ApiError(0, 'interrupted', 'A geração do relatório foi interrompida. Tente de novo.')
}
