import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/components/layout/AppShell'
import { AuthContext } from '@/features/auth/auth-context'
import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import { CategoriesPage } from './CategoriesPage'
import { ReportsPage } from './ReportsPage'
import { RunReportPage } from './RunReportPage'
import type { CategoriesOverview, ReportDetail, ReportSummary } from './types'

const ADMIN = authenticatedAuth(['report:run', 'report:create', 'report:edit', 'report:delete'])
const VIEWER = authenticatedAuth(['report:run'])

const OVERVIEW: CategoriesOverview = {
  categories: [
    { id: 'c1', name: 'Cadastros', report_count: 1, subcategories: [] },
    { id: 'c2', name: 'Rescisão', report_count: 1, subcategories: [] },
    { id: 'c9', name: 'Anuais', report_count: 0, subcategories: [] },
  ],
}

function report(id: string, name: string, category: ReportSummary['category']): ReportSummary {
  return {
    id,
    code: Number(id.slice(1)),
    name,
    description: null,
    category,
    current_version: 1,
    created_at: '2026-09-29T12:00:00Z',
    updated_at: '2026-09-29T12:00:00Z',
    updated_by: null,
    needs_attention: false,
    data_sources: [],
    archived_at: null,
  }
}

function detail(summary: ReportSummary): ReportDetail {
  return {
    ...summary,
    version: { number: 1, source: 'user', restored_from: null, note: null, problem_count: 0, created_at: summary.created_at, created_by: null },
    definition: {},
    errors: [],
    warnings: [],
  }
}

const QUESTION = { key: 'desde', label: 'Desde', type: 'date', required: false, multiple: false, options: null, default: null }

const REPORTS = [
  report('r1', 'Ficha cadastral', { id: 'c1', name: 'Cadastros', parent: null }),
  report('r2', 'Termo de rescisão', { id: 'c2', name: 'Rescisão', parent: null }),
]

afterEach(() => vi.unstubAllGlobals())

describe('Relatórios por categoria', () => {
  it('pelo endereço, só os da pasta', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports')) return jsonResponse(200, REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', url: '/relatorios?categoria=c1', auth: VIEWER })
    expect(await screen.findByRole('heading', { name: 'Cadastros', level: 1 })).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Relatórios' })
    expect(within(table).getAllByRole('link').map((a) => a.textContent)).toEqual(['Ficha cadastral'])
    expect(within(table).getByRole('link', { name: 'Ficha cadastral' })).toHaveAttribute('href', '/relatorios/r1')
  })

  it('categoria que não existe mais', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports')) return jsonResponse(200, REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', url: '/relatorios?categoria=removida', auth: VIEWER })
    expect(await screen.findByText(/Esta categoria não existe mais/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver todos os relatórios' })).toHaveAttribute('href', '/relatorios')
  })

  it('categoria vazia oferece criar ali, já na categoria', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports')) return jsonResponse(200, REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', url: '/relatorios?categoria=c9', auth: ADMIN })
    expect(await screen.findByText('Nenhum relatório em “Anuais” ainda')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Novo relatório' })).toHaveAttribute('href', '/relatorios/novo?categoria=c9')
  })

  it('a página “Relatórios” mostra todos na tabela, com a pasta de cada um', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports')) return jsonResponse(200, REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', auth: ADMIN })
    const table = await screen.findByRole('table', { name: 'Relatórios' })
    expect(within(table).getAllByRole('link').map((a) => a.textContent)).toEqual(['Ficha cadastral', 'Termo de rescisão'])
    expect(within(table).getByRole('columnheader', { name: 'Pasta' })).toBeInTheDocument()
    expect(within(table).getByText('Cadastros')).toBeInTheDocument()
    expect(within(table).getByText('Rescisão')).toBeInTheDocument()
    // Sem pasta escolhida, não há “Novo relatório” (todo relatório nasce numa pasta).
    expect(screen.queryByRole('link', { name: 'Novo relatório' })).not.toBeInTheDocument()
  })

  it('a caixa da tabela tem tamanho fixo e rola por dentro', async () => {
    const user = userEvent.setup()
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports')) return jsonResponse(200, REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', url: '/relatorios?categoria=c1', auth: ADMIN })
    const table = await screen.findByRole('table', { name: 'Relatórios' })
    const box = table.parentElement as HTMLElement
    expect(box).toHaveClass('overflow-y-auto')
    // Sempre a altura de 12 relatórios (12 × 50 px), com 1 ou 100 relatórios na pasta.
    expect(box.style.height).toBe('600px')
    // Buscando, a caixa fica do mesmo tamanho (mesmo sem nada encontrado).
    await user.type(screen.getByRole('searchbox', { name: 'Buscar relatório' }), 'xyz')
    expect(screen.getByText('Nenhum relatório encontrado para “xyz”.').parentElement).toHaveStyle({ height: '600px' })
  })

  it('ações do relatório no “⋯” da lista: editar, histórico, agendar e mover de pasta (e avisa quando o código muda)', async () => {
    const user = userEvent.setup()
    const bodies: unknown[] = []
    mockFetch((url, init) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports/r1') && init?.method === 'PATCH') {
        bodies.push(JSON.parse(String(init.body)))
        // O 001 já existia em “Rescisão”: foi com o próximo livre de lá.
        return jsonResponse(200, { ...report('r1', 'Ficha cadastral', { id: 'c2', name: 'Rescisão', parent: null }), code: 4 })
      }
      if (url.endsWith('/reports')) return jsonResponse(200, REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', auth: ADMIN })
    // Sem a coluna “Alterado”: no lugar dela, o “⋯”.
    expect(await screen.findByRole('button', { name: 'Ações de “Ficha cadastral”' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: /Alterado/ })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Ações de “Ficha cadastral”' }))
    const menu = screen.getByRole('menu', { name: 'Ações de “Ficha cadastral”' })
    expect(within(menu).getByRole('menuitem', { name: 'Editar' })).toHaveAttribute('href', '/relatorios/r1/editar')
    expect(within(menu).getByRole('menuitem', { name: 'Histórico' })).toHaveAttribute('href', '/relatorios/r1/versoes')
    expect(within(menu).getByRole('menuitem', { name: 'Agendar envio' })).toHaveAttribute('href', '/agendamentos/novo?relatorio=r1')
    await user.click(within(menu).getByRole('menuitem', { name: 'Mover para…' }))
    const dialog = screen.getByRole('dialog', { name: 'Mover para outra pasta' })
    const folder = within(dialog).getByRole('combobox', { name: 'Pasta' })
    expect(within(folder).queryByRole('option', { name: 'Sem categoria' })).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Mover' })).toBeDisabled()
    await user.selectOptions(folder, 'Rescisão')
    await user.click(within(dialog).getByRole('button', { name: 'Mover' }))
    expect(await screen.findByText('“Ficha cadastral” foi para “Rescisão” com o código 004 (o 001 já existia lá).')).toBeInTheDocument()
    expect(bodies).toEqual([{ category_id: 'c2' }])
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('na tela de rodar, nenhuma ação: editar, histórico, agendar e mover ficam no “⋯” da lista', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/reports/r1/parameters')) return jsonResponse(200, [QUESTION])
      if (url.endsWith('/reports/r1')) return jsonResponse(200, detail(REPORTS[0]!))
    })
    renderPage(<RunReportPage />, { path: '/relatorios/:id', url: '/relatorios/r1', auth: ADMIN })
    expect(await screen.findByRole('heading', { name: '001 Ficha cadastral', level: 1 })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Agendar envio' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Editar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Histórico' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Mover para…' })).not.toBeInTheDocument()
  })
})

describe('Organizar categorias', () => {
  it('inclui, avisa nome repetido, reordena; só remove pasta vazia', async () => {
    const user = userEvent.setup()
    const calls: { method: string; url: string; body: unknown }[] = []
    mockFetch((url, init) => {
      const method = init?.method ?? 'GET'
      if (method !== 'GET') calls.push({ method, url: url.replace('/api/v1', ''), body: init?.body ? JSON.parse(String(init.body)) : null })
      if (url.endsWith('/report-categories') && method === 'GET') return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/report-categories') && method === 'POST') {
        const name = (JSON.parse(String(init?.body)) as { name: string }).name
        if (name === 'cadastros') return errorResponse(409, 'duplicate_category', 'Já existe a categoria “cadastros”.')
        return jsonResponse(200, { ...OVERVIEW, categories: [...OVERVIEW.categories, { id: 'c3', name, report_count: 0, subcategories: [] }] })
      }
      if (url.endsWith('/report-categories/order')) return jsonResponse(200, OVERVIEW)
      if (url.endsWith('/report-categories/c1/removal')) return jsonResponse(200, { reports: 3, archived: 0 })
      if (url.endsWith('/report-categories/c9/removal')) return jsonResponse(200, { reports: 0, archived: 0 })
      if (url.endsWith('/report-categories/c9') && method === 'DELETE') return jsonResponse(200, { categories: OVERVIEW.categories.slice(0, 2) })
      if (url.endsWith('/reports')) return jsonResponse(200, [])
    })
    renderPage(<CategoriesPage />, { path: '/relatorios/categorias', auth: ADMIN })

    const input = await screen.findByRole('textbox', { name: 'Nova categoria' })
    await user.type(input, 'cadastros')
    await user.click(screen.getByRole('button', { name: 'Incluir' }))
    expect(await screen.findByText('Já existe a categoria “cadastros”.')).toBeInTheDocument()
    await user.clear(input)
    await user.type(input, 'Treinamentos')
    await user.click(screen.getByRole('button', { name: 'Incluir' }))
    expect(await screen.findByText('“Treinamentos” incluída.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Descer “Cadastros”' }))
    expect(calls.find((c) => c.url.endsWith('/order'))?.body).toEqual({ ids: ['c2', 'c1', 'c9', 'c3'], parent_id: null })

    // Com relatórios, não remove: pede para mover antes.
    const row = screen.getByText('Cadastros').closest('li') as HTMLElement
    await user.click(within(row).getByRole('button', { name: 'Remover' }))
    expect(
      await within(row).findByText('“Cadastros” tem 3 relatórios. Mova para outra pasta antes de remover.'),
    ).toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: 'Sim, remover' })).not.toBeInTheDocument()

    const empty = screen.getByText('Anuais').closest('li') as HTMLElement
    await user.click(within(empty).getByRole('button', { name: 'Remover' }))
    expect(await within(empty).findByText('Remover “Anuais”? Ela está vazia.')).toBeInTheDocument()
    await user.click(within(empty).getByRole('button', { name: 'Sim, remover' }))
    expect(await screen.findByText('“Anuais” removida.')).toBeInTheDocument()
    expect(calls.at(-1)).toMatchObject({ method: 'DELETE', url: '/report-categories/c9' })
  })

  it('só quem pode excluir relatórios organiza', async () => {
    mockFetch((url) => (url.endsWith('/report-categories') ? jsonResponse(200, OVERVIEW) : undefined))
    renderPage(<CategoriesPage />, { path: '/relatorios/categorias', auth: VIEWER })
    expect(await screen.findByText(/organizadas por quem pode excluir relatórios/)).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Nova categoria' })).not.toBeInTheDocument()
  })
})

describe('Menu lateral com as categorias', () => {
  it('“Relatórios” abre as categorias e marca a escolhida', async () => {
    mockFetch((url) => (url.endsWith('/report-categories') ? jsonResponse(200, OVERVIEW) : undefined))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuthContext.Provider value={VIEWER}>
          <MemoryRouter initialEntries={['/relatorios?categoria=c2']}>
            <Routes>
              <Route element={<AppShell />}>
                <Route path="/relatorios" element={<p>Lista</p>} />
              </Route>
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    )
    const menu = screen.getByRole('complementary', { name: 'Menu lateral' })
    expect(within(menu).getByRole('button', { name: 'Relatórios' })).toHaveAttribute('aria-expanded', 'true')
    const rescisao = await within(menu).findByRole('link', { name: 'Rescisão' })
    expect(rescisao).toHaveAttribute('href', '/relatorios?categoria=c2')
    expect(rescisao).toHaveAttribute('aria-current', 'page')
    expect(within(menu).queryByRole('link', { name: 'Todos os relatórios' })).not.toBeInTheDocument()
    expect(within(menu).queryByRole('link', { name: 'Sem categoria' })).not.toBeInTheDocument()
  })
})

const WITH_SUBS: CategoriesOverview = {
  categories: [
    {
      id: 'c3',
      name: 'Colaborador',
      report_count: 1,
      subcategories: [
        { id: 's1', name: 'Documentos', report_count: 1 },
        { id: 's2', name: 'Históricos', report_count: 0 },
      ],
    },
    { id: 'c9', name: 'Anuais', report_count: 1, subcategories: [] },
  ],
}
const COLLABORATOR = { id: 'c3', name: 'Colaborador' }
const SUB_REPORTS = [
  report('r1', 'Ficha do colaborador', { ...COLLABORATOR, parent: null }),
  report('r2', 'Contratos', { id: 's1', name: 'Documentos', parent: COLLABORATOR }),
  report('r3', 'Fora', { id: 'c9', name: 'Anuais', parent: null }),
]

describe('Subcategorias', () => {
  it('categoria com subcategorias não tem tela: volta a todos, e o que está direto nela pede para mover', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, WITH_SUBS)
      if (url.endsWith('/reports')) return jsonResponse(200, SUB_REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', url: '/relatorios?categoria=c3', auth: ADMIN })
    expect(await screen.findByRole('heading', { name: 'Relatórios', level: 1 })).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Relatórios' })
    expect(within(table).getAllByRole('link').map((a) => a.textContent)).toEqual(['Ficha do colaborador', 'Contratos', 'Fora'])
    // O que ficou direto na categoria (de antes das subcategorias) aparece para ser movido.
    const row = within(table).getByRole('link', { name: 'Ficha do colaborador' }).closest('tr') as HTMLElement
    expect(within(row).getByText('Mover para uma subcategoria')).toBeInTheDocument()
    // A pasta aparece como etiqueta (só o nome); o caminho inteiro fica na dica.
    expect(within(table).getByTitle('Colaborador › Documentos')).toHaveTextContent('Documentos')
  })

  it('na subcategoria: o caminho no topo e “Novo relatório” já nela', async () => {
    mockFetch((url) => {
      if (url.endsWith('/report-categories')) return jsonResponse(200, WITH_SUBS)
      if (url.endsWith('/reports')) return jsonResponse(200, SUB_REPORTS)
    })
    renderPage(<ReportsPage />, { path: '/relatorios', url: '/relatorios?categoria=s1', auth: ADMIN })
    expect(await screen.findByRole('heading', { name: 'Documentos', level: 1 })).toBeInTheDocument()
    expect(within(await screen.findByRole('table', { name: 'Relatórios' })).getAllByRole('link').map((a) => a.textContent)).toEqual([
      'Contratos',
    ])
    expect(screen.getByRole('link', { name: 'Novo relatório' })).toHaveAttribute('href', '/relatorios/novo?categoria=s1')
  })

  it('organizar: inclui e reordena subcategorias; remover pede pasta vazia', async () => {
    const user = userEvent.setup()
    const calls: { method: string; url: string; body: unknown }[] = []
    mockFetch((url, init) => {
      const method = init?.method ?? 'GET'
      if (method !== 'GET') calls.push({ method, url: url.replace('/api/v1', ''), body: init?.body ? JSON.parse(String(init.body)) : null })
      if (url.endsWith('/report-categories') && method === 'GET') return jsonResponse(200, WITH_SUBS)
      if (url.endsWith('/s1/removal')) return jsonResponse(200, { reports: 1, archived: 0 })
      if (url.endsWith('/c3/removal')) return jsonResponse(200, { reports: 3, archived: 0 })
      return jsonResponse(200, WITH_SUBS)
    })
    renderPage(<CategoriesPage />, { path: '/relatorios/categorias', auth: ADMIN })
    const subs = await screen.findByRole('list', { name: 'Subcategorias de Colaborador' })
    expect(within(subs).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      expect.stringContaining('Documentos'),
      expect.stringContaining('Históricos'),
    ])
    expect(screen.getByText('1 relatório direto nela · 2 subcategorias')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Nova subcategoria em “Colaborador”' }))
    await user.type(screen.getByRole('textbox', { name: 'Nome da subcategoria em “Colaborador”' }), 'Salários')
    await user.click(within(subs).getByRole('button', { name: 'Incluir' }))
    expect(await screen.findByText('“Salários” incluída em “Colaborador”.')).toBeInTheDocument()
    expect(calls.at(-1)).toMatchObject({ method: 'POST', body: { name: 'Salários', parent_id: 'c3' } })

    await user.click(screen.getByRole('button', { name: 'Descer “Documentos”' }))
    expect(calls.at(-1)?.body).toEqual({ ids: ['s2', 's1'], parent_id: 'c3' })

    const row = within(subs).getByText('Documentos').closest('li') as HTMLElement
    await user.click(within(row).getByRole('button', { name: 'Remover' }))
    expect(
      await within(row).findByText('“Documentos” tem 1 relatório. Mova para outra pasta antes de remover.'),
    ).toBeInTheDocument()

    const top = screen.getByText('Colaborador').closest('li') as HTMLElement
    await user.click(within(top).getAllByRole('button', { name: 'Remover' })[0]!)
    expect(
      await within(top).findByText('“Colaborador” tem 3 relatórios. Mova para outra pasta antes de remover.'),
    ).toBeInTheDocument()
  })

  it('no menu, a categoria com subcategorias só abre e fecha (e já vem aberta dentro de uma)', async () => {
    const user = userEvent.setup()
    mockFetch((url) => (url.endsWith('/report-categories') ? jsonResponse(200, WITH_SUBS) : undefined))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuthContext.Provider value={VIEWER}>
          <MemoryRouter initialEntries={['/relatorios?categoria=s1']}>
            <Routes>
              <Route element={<AppShell />}>
                <Route path="/relatorios" element={<p>Lista</p>} />
              </Route>
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    )
    const menu = screen.getByRole('complementary', { name: 'Menu lateral' })
    const toggle = await within(menu).findByRole('button', { name: 'Colaborador' })
    expect(within(menu).queryByRole('link', { name: 'Colaborador' })).not.toBeInTheDocument()
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(within(menu).getByRole('link', { name: 'Documentos' })).toHaveAttribute('aria-current', 'page')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(within(menu).queryByRole('link', { name: 'Documentos' })).not.toBeInTheDocument()
  })
})
