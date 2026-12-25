import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import { CatalogPage } from './CatalogPage'
import { StudyReviewPage } from './StudyReviewPage'
import type { Study, StudyState, TableSuggestions } from './types'

const MANAGER = authenticatedAuth(['datasource:read', 'datasource:manage'])
const SOURCE = { id: 'ds1', name: 'ERP', kind: 'sqlserver', kind_label: 'SQL Server', database: 'erp_demo' }
const TABLE = {
  id: 't1',
  schema_name: 'dbo',
  name: 'ben_tip',
  kind: 'table',
  comment: null,
  label: null,
  description: null,
  enabled: true,
  edited: false,
  column_count: 4,
  removed: false,
}

function study(overrides: Partial<Study> = {}): Study {
  return {
    id: 's1',
    status: 'running',
    prefix: 'ben_',
    created_at: new Date().toISOString(),
    finished_at: null,
    table_count: 2,
    done_count: 1,
    suggestion_count: 0,
    pending_count: 0,
    model: null,
    error: null,
    ...overrides,
  }
}

function state(overrides: Partial<StudyState> = {}): StudyState {
  return { candidates: 4, max_tables: 300, ai_available: true, study: null, ...overrides }
}

function renderCatalog(states: (prefix: string, posted: boolean) => StudyState) {
  let posted: unknown = null
  const fetchMock = mockFetch((url, init) => {
    if (url.endsWith('/datasources/ds1')) return jsonResponse(200, SOURCE)
    if (url.endsWith('/datasources/ds1/catalog')) return jsonResponse(200, { last_discovery: null, tables: [TABLE] })
    if (url.includes('/catalog/study')) {
      if (init?.method === 'POST') {
        posted = JSON.parse(String(init.body))
        return jsonResponse(202, study({ status: 'queued', done_count: 0 }))
      }
      const prefix = new URL(url, 'http://x').searchParams.get('prefix') ?? ''
      return jsonResponse(200, states(prefix, posted !== null))
    }
    return undefined
  })
  renderPage(<CatalogPage />, { path: '/fontes/:id/tabelas', url: '/fontes/ds1/tabelas', auth: MANAGER })
  return { fetchMock, posted: () => posted }
}

describe('Estudar o banco com a IA', () => {
  it('conta as tabelas, começa o estudo e mostra o andamento', async () => {
    const view = renderCatalog((prefix, posted) =>
      posted ? state({ candidates: 4, study: study() }) : state({ candidates: prefix === 'ben_' ? 2 : 4 }),
    )
    const user = userEvent.setup()
    expect(await screen.findByRole('heading', { name: 'Estudar o banco com a IA' })).toBeInTheDocument()
    expect(screen.getByText(/4 tabelas ainda não têm nome amigável/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Estudar' }))

    const dialog = await screen.findByRole('dialog', { name: 'Estudar o banco com a IA' })
    expect(await within(dialog).findByText(/4 tabelas serão estudadas \(cerca de 1 pedido à IA\)/)).toBeInTheDocument()
    expect(within(dialog).getByText(/nunca os dados/)).toBeInTheDocument()
    await user.type(within(dialog).getByRole('textbox'), 'ben_')
    expect(await within(dialog).findByText(/2 tabelas serão estudadas/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Estudar' }))

    expect(await screen.findByText('Estudando: 1 de 2 tabelas…')).toBeInTheDocument()
    expect(view.posted()).toEqual({ prefix: 'ben_' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('leva às sugestões quando o estudo termina; sem IA, nada aparece', async () => {
    renderCatalog(() => state({ candidates: 1, study: study({ status: 'done', done_count: 2, suggestion_count: 6, pending_count: 6 }) }))
    expect(await screen.findByText('6 sugestões esperam a sua revisão.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Revisar sugestões' })).toHaveAttribute('href', '/fontes/ds1/sugestoes/s1')
  })

  it('não aparece sem IA', async () => {
    renderCatalog(() => state({ ai_available: false }))
    expect(await screen.findByRole('link', { name: /ben_tip/ })).toBeInTheDocument()
    expect(screen.queryByText('Estudar o banco com a IA')).not.toBeInTheDocument()
  })
})

describe('StudyReviewPage', () => {
  const SUGGESTIONS: TableSuggestions[] = [
    {
      table_id: 't1',
      table_name: 'ben_pes',
      schema_name: 'dbo',
      table: { id: 'a', column: '', label: 'Benefícios dos colaboradores', description: 'Quem recebe cada benefício.', status: 'pending' },
      columns: [{ id: 'b', column: 'dt_ini', label: 'Início', description: null, status: 'pending' }],
      links: [
        { id: 'c', name: 'Colaborador', to_table: 'Colaboradores', to_table_name: 'cad_pes', pairs: ['cd_emp = cd_emp', 'nr_mat = nr_mat'], status: 'pending' },
      ],
    },
  ]

  it('aprova o marcado e descarta o resto', async () => {
    let decided: unknown = null
    mockFetch((url, init) => {
      if (url.endsWith('/catalog/study/s1/suggestions')) return jsonResponse(200, decided ? [] : SUGGESTIONS)
      if (url.endsWith('/catalog/study/s1/decide')) {
        decided = JSON.parse(String(init?.body))
        return jsonResponse(200, { accepted: 2, rejected: 1, skipped: [] })
      }
      return undefined
    })
    renderPage(<StudyReviewPage />, { path: '/fontes/:id/sugestoes/:studyId', url: '/fontes/ds1/sugestoes/s1', auth: MANAGER })
    const user = userEvent.setup()
    expect(await screen.findByText('Nome da tabela: Benefícios dos colaboradores')).toBeInTheDocument()
    expect(screen.getByText('(cd_emp = cd_emp, nr_mat = nr_mat)')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Aprovar 3 marcadas e descartar o resto' })).toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: /dt_ini/ }))
    await user.click(screen.getByRole('button', { name: 'Aprovar 2 marcadas e descartar o resto' }))

    expect(await screen.findByText(/2 sugestões aprovadas e 1 descartada/)).toBeInTheDocument()
    expect(decided).toEqual({ accept: ['a', 'c'], reject: ['b'] })
    expect(await screen.findByText('Nada para revisar.')).toBeInTheDocument()
  })
})
