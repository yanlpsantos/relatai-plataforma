import { describe, expect, it } from 'vitest'

import { ApiError } from '@/lib/api'
import { mockFetch } from '@/test/http'

import { postWithProgress, type Progress } from './progress'

const ndjson = (lines: unknown[]) =>
  new Response(lines.map((line) => JSON.stringify(line)).join('\n') + '\n', {
    status: 200,
    headers: { 'Content-Type': 'application/x-ndjson' },
  })

const step = (stage: Progress['stage'], percent: number, extra: Partial<Progress> = {}) => ({
  type: 'progress',
  stage,
  percent,
  dataset: 1,
  datasets: 1,
  done: null,
  total: null,
  records: null,
  ...extra,
})

describe('andamento do relatório', () => {
  it('pede o andamento, avisa cada etapa e devolve o relatório', async () => {
    const fetchMock = mockFetch(() =>
      ndjson([
        step('checking', 1),
        step('counting', 5),
        step('reading', 47, { done: 500, total: 1000, records: 1843200 }),
        step('building', 97, { records: 1843200 }),
        { type: 'result', report: { schema_version: 1, body: [] } },
      ]),
    )
    const seen: Progress[] = []
    const report = await postWithProgress('/reports/r1/run', { values: {} }, (p) => seen.push(p))
    expect(report).toEqual({ schema_version: 1, body: [] })
    expect(seen.map((p) => [p.stage, p.percent])).toEqual([
      ['checking', 1],
      ['counting', 5],
      ['reading', 47],
      ['building', 97],
    ])
    expect(seen[2]).toMatchObject({ done: 500, total: 1000, records: 1843200 })
    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>
    expect(headers.Accept).toBe('application/x-ndjson')
  })

  it('relatório grande chega em partes: avisa o recebimento e junta as linhas enxutas', async () => {
    const table = {
      type: 'data_table',
      dataset: 'd',
      style: { lines: 'rows', striped: false, compact: false },
      columns: [{ key: 'nome', title: 'Nome', align: 'left', width_pct: null }],
      items: [],
      totals: [],
      empty_message: null,
      shown: 3,
      total: 3,
      truncated: false,
      notice: null,
    }
    mockFetch(() =>
      ndjson([
        step('building', 82),
        { type: 'result', report: { header: [], body: [table], footer: [] }, parts: [{ region: 'body', index: 0, rows: 3 }] },
        { type: 'part', region: 'body', index: 0, items: [['Ana'], ['Bia']], rows: 2 },
        {
          type: 'part',
          region: 'body',
          index: 0,
          items: [{ type: 'group', level: 1, label: 'Depto', value: { text: 'X', value: null }, title: 'Depto: X', items: [['Caio']], subtotals: [] }],
          rows: 1,
        },
        { type: 'done' },
      ]),
    )
    const seen: Progress[] = []
    const report = await postWithProgress('/reports/r1/run', {}, (p) => seen.push(p))
    const receiving = seen.filter((p) => p.stage === 'receiving')
    expect(receiving.map((p) => [p.done, p.total])).toEqual([
      [0, 3],
      [2, 3],
      [3, 3],
    ])
    expect(receiving.map((p) => p.percent)).toEqual([85, 94, 99])
    const items = (report.body[0] as { items: unknown[] }).items
    expect(items).toEqual([
      { type: 'row', cells: [{ text: 'Ana', value: null }] },
      { type: 'row', cells: [{ text: 'Bia', value: null }] },
      {
        type: 'group',
        level: 1,
        label: 'Depto',
        value: { text: 'X', value: null },
        title: 'Depto: X',
        items: [{ type: 'row', cells: [{ text: 'Caio', value: null }] }],
        subtotals: [],
      },
    ])
  })

  it('o erro no meio da geração vira o mesmo erro da API', async () => {
    mockFetch(() =>
      ndjson([
        step('checking', 1),
        { type: 'error', status: 422, error: { code: 'invalid_parameters', message: 'Algumas respostas têm problemas.' } },
      ]),
    )
    const error = await postWithProgress('/reports/r1/run', {}, () => undefined).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 422, code: 'invalid_parameters' })
  })

  it('interrompida sem resultado: avisa para tentar de novo', async () => {
    mockFetch(() => ndjson([step('checking', 1)]))
    await expect(postWithProgress('/reports/r1/run', {}, () => undefined)).rejects.toMatchObject({ code: 'interrupted' })
  })
})
