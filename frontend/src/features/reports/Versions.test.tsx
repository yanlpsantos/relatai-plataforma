import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import { RunReportPage } from './RunReportPage'
import type { Comparison, RenderedReport, ReportDetail, VersionInfo } from './types'
import { VersionsPage } from './VersionsPage'

const EDITOR = authenticatedAuth(['report:run', 'report:edit'])
const VIEWER = authenticatedAuth(['report:run'])

function version(number: number, overrides: Partial<VersionInfo> = {}): VersionInfo {
  return {
    number,
    source: 'user',
    restored_from: null,
    note: null,
    problem_count: 0,
    created_at: '2026-09-29T17:43:00Z',
    created_by: { id: 'u1', name: 'Ana Souza' },
    ...overrides,
  }
}

function detail(current: number, shown = current): ReportDetail {
  return {
    id: 'r1',
    code: 1,
    name: 'Colaboradores ativos',
    description: null,
    category: null,
    current_version: current,
    created_at: '2026-09-28T12:00:00Z',
    updated_at: '2026-09-29T17:43:00Z',
    updated_by: { id: 'u1', name: 'Ana Souza' },
    needs_attention: false,
    data_sources: [],
    archived_at: null,
    version: version(shown),
    definition: {},
    errors: [],
    warnings: [],
  }
}

const VERSIONS = [
  version(3, { note: 'Incluí o cargo' }),
  version(2, { source: 'restore', restored_from: 1, problem_count: 2 }),
  version(1),
]

const CHANGES: Comparison = {
  from_version: 2,
  to_version: 3,
  summary: [{ area: 'layout', message: 'No corpo: Tabela de “dados” alterada (colunas incluídas: cargo)' }],
  technical: [{ path: 'layout.body[1].columns[2]', before: null, after: { key: 'cargo' } }],
}

function renderVersions({ auth = EDITOR, restore }: { auth?: typeof EDITOR; restore?: () => Response } = {}) {
  const restored: unknown[] = []
  let versions = VERSIONS
  let current = 3
  mockFetch((url, init) => {
    if (url.endsWith('/reports/r1')) return jsonResponse(200, detail(current))
    if (url.endsWith('/reports/r1/versions')) return jsonResponse(200, versions)
    if (url.includes('/reports/r1/compare?from=2&to=3')) return jsonResponse(200, CHANGES)
    if (url.includes('/reports/r1/compare?from=1&to=3')) return jsonResponse(200, { ...CHANGES, from_version: 1, summary: [], technical: [] })
    if (url.endsWith('/reports/r1/restore')) {
      restored.push(JSON.parse(String(init?.body)))
      const response = restore?.()
      if (response) return response
      versions = [version(4, { source: 'restore', restored_from: 1 }), ...VERSIONS]
      current = 4
      return jsonResponse(200, { ...detail(4), saved: true })
    }
  })
  renderPage(<VersionsPage />, { path: '/relatorios/:id/versoes', url: '/relatorios/r1/versoes', auth })
  return { restored }
}

describe('Histórico de versões', () => {
  it('lista quem salvou, a observação e de onde veio; mostra o que mudou', async () => {
    const user = userEvent.setup()
    renderVersions()
    const items = await screen.findAllByRole('listitem')
    expect(within(items[0] as HTMLElement).getByText('atual')).toBeInTheDocument()
    expect(within(items[0] as HTMLElement).getByText('“Incluí o cargo”')).toBeInTheDocument()
    expect(within(items[1] as HTMLElement).getByText('Restaurou a versão 1.')).toBeInTheDocument()
    expect(within(items[1] as HTMLElement).getByText('Precisava de ajustes quando foi salva.')).toBeInTheDocument()
    // A atual não se restaura nem se roda por aqui; a primeira não tem “o que mudou”.
    expect(within(items[0] as HTMLElement).queryByRole('button', { name: /Restaurar/ })).not.toBeInTheDocument()
    expect(within(items[2] as HTMLElement).queryByRole('button', { name: 'O que mudou' })).not.toBeInTheDocument()
    expect(within(items[2] as HTMLElement).getByRole('link', { name: 'Rodar esta versão' })).toHaveAttribute('href', '/relatorios/r1?versao=1')

    await user.click(within(items[0] as HTMLElement).getByRole('button', { name: 'O que mudou' }))
    const changes = await screen.findByRole('region', { name: 'O que mudou na versão 3' })
    expect(within(changes).getByText('No corpo: Tabela de “dados” alterada (colunas incluídas: cargo)')).toBeInTheDocument()
    expect(within(changes).getByText('Detalhes técnicos (1)')).toBeInTheDocument()

    await user.click(within(items[2] as HTMLElement).getByRole('button', { name: 'Comparar com a atual' }))
    expect(await screen.findByText('Nenhuma diferença.')).toBeInTheDocument()
  })

  it('restaura com confirmação e observação', async () => {
    const user = userEvent.setup()
    const { restored } = renderVersions()
    const items = await screen.findAllByRole('listitem')
    await user.click(within(items[2] as HTMLElement).getByRole('button', { name: 'Restaurar' }))
    expect(screen.getByText(/Restaurar a versão 1\? Uma versão nova \(4\)/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Observação (opcional)'), 'voltar ao começo')
    await user.click(screen.getByRole('button', { name: 'Sim, restaurar' }))
    expect(await screen.findByText('A versão 1 voltou a valer: ela virou a versão 4. Nada foi apagado.')).toBeInTheDocument()
    expect(restored).toEqual([{ version: 1, base_version: 3, note: 'voltar ao começo' }])
    await waitFor(() => expect(screen.getByRole('heading', { name: /Versão 4/ })).toBeInTheDocument())
  })

  it('outra pessoa salvou antes: avisa e não restaura', async () => {
    const user = userEvent.setup()
    renderVersions({ restore: () => errorResponse(409, 'version_conflict', 'Outra pessoa salvou.') })
    const items = await screen.findAllByRole('listitem')
    await user.click(within(items[1] as HTMLElement).getByRole('button', { name: 'Restaurar' }))
    await user.click(screen.getByRole('button', { name: 'Sim, restaurar' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Alguém salvou uma versão nova enquanto isso')
  })

  it('quem só roda vê o histórico, mas não restaura', async () => {
    renderVersions({ auth: VIEWER })
    const items = await screen.findAllByRole('listitem')
    expect(within(items[1] as HTMLElement).getByRole('link', { name: 'Rodar esta versão' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Restaurar' })).not.toBeInTheDocument()
  })
})

describe('Rodar uma versão anterior', () => {
  it('avisa qual versão está aberta e roda essa versão', async () => {
    const bodies: unknown[] = []
    const rendered: RenderedReport = {
      schema_version: 1,
      generated_at: '2026-09-30T08:00:00-03:00',
      page: { size: 'A4', orientation: 'portrait', margins_mm: [20, 15, 20, 15] },
      parameters: [],
      header: [],
      body: [],
      footer: [],
      report: { id: 'r1', name: 'Colaboradores ativos', version: 2 },
      debug: null,
    }
    mockFetch((url, init) => {
      if (url.endsWith('/reports/r1')) return jsonResponse(200, detail(3))
      if (url.endsWith('/reports/r1?version=2')) return jsonResponse(200, detail(3, 2))
      if (url.endsWith('/reports/r1/parameters?version=2')) return jsonResponse(200, [])
      if (url.endsWith('/reports/r1/run')) {
        bodies.push(JSON.parse(String(init?.body)))
        return jsonResponse(200, rendered)
      }
    })
    renderPage(<RunReportPage />, { path: '/relatorios/:id', url: '/relatorios/r1?versao=2', auth: VIEWER })
    expect(await screen.findByText(/Você está vendo a/)).toHaveTextContent('versão 2')
    expect(screen.getByRole('link', { name: 'Ver a atual' })).toHaveAttribute('href', '/relatorios/r1')
    expect(screen.getByRole('link', { name: 'Voltar ao histórico' })).toHaveAttribute('href', '/relatorios/r1/versoes')
    await waitFor(() => expect(bodies).toEqual([{ values: {}, version: 2 }]))
  })
})
