import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, waitForElementToBeRemoved, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AuthContext } from '@/features/auth/auth-context'
import type { Column, Relationship, TableDetail, TableSummary } from '@/features/catalog/types'
import { jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth } from '@/test/render'

import { type Definition, newDefinition } from './definition'
import { EditorPage } from './EditorPage'
import { NewReportPage } from './NewReportPage'

const AUTH = authenticatedAuth(['datasource:read', 'report:run', 'report:create', 'report:edit'])

function summary(overrides: Partial<TableSummary>): TableSummary {
  return {
    id: 't1',
    schema_name: 'hr',
    name: 'employees',
    kind: 'table',
    comment: null,
    label: 'Colaboradores',
    description: 'Quem trabalha na empresa',
    enabled: true,
    edited: false,
    column_count: 3,
    removed: false,
    ...overrides,
  }
}

function column(overrides: Partial<Column> & Pick<Column, 'id' | 'name'>): Column {
  return {
    position: 1,
    data_type: 'TEXT',
    logical_type: 'text',
    nullable: true,
    primary_key: false,
    comment: null,
    label: null,
    description: null,
    enabled: true,
    edited: false,
    removed: false,
    ...overrides,
  }
}

const LINK: Relationship = {
  id: 'r1',
  origin: 'declared',
  name: 'Departamento',
  custom_name: null,
  enabled: true,
  removed: false,
  broken: false,
  type_mismatch: false,
  from_table_id: 't1',
  from_table: 'Colaboradores',
  from_table_name: 'employees',
  to_table_id: 't2',
  to_table: 'Departamentos',
  to_table_name: 'departments',
  pairs: [{ from_column: { name: 'department_id', label: null }, to_column: { name: 'id', label: null } }],
}

const EMPLOYEES: TableDetail = {
  ...summary({}),
  columns: [
    column({ id: 'c1', name: 'registration_number', label: 'Matrícula', logical_type: 'integer' }),
    column({ id: 'c2', name: 'full_name', label: 'Nome completo' }),
    column({ id: 'c3', name: 'photo', label: 'Foto', logical_type: 'binary', enabled: false }),
    column({ id: 'c4', name: 'admission_date', label: 'Data de admissão', logical_type: 'date' }),
    column({ id: 'c5', name: 'salary', label: 'Salário', logical_type: 'decimal' }),
  ],
  references: [LINK],
  referenced_by: [],
  external_references: [],
}

const DEPARTMENTS: TableDetail = {
  ...summary({ id: 't2', name: 'departments', label: 'Departamentos', description: null }),
  columns: [column({ id: 'd1', name: 'name', label: 'Nome do departamento' })],
  references: [],
  referenced_by: [],
  external_references: [],
}

const SOURCE = { id: 'ds1', name: 'RH Demo', kind_label: 'PostgreSQL', database: 'hr', discovered_at: '2026-09-01T00:00:00Z' }

function saved(id: string, name: string, definition: unknown, version = 1, code = 7) {
  return {
    id,
    code,
    name,
    description: null,
    category: null,
    current_version: version,
    created_at: '2026-09-29T12:00:00Z',
    updated_at: '2026-09-29T12:00:00Z',
    updated_by: null,
    needs_attention: false,
    data_sources: [{ id: 'ds1', name: 'RH Demo' }],
    archived_at: null,
    version: { number: version, source: 'user', restored_from: null, note: null, problem_count: 0, created_at: '2026-09-29T12:00:00Z', created_by: null },
    definition,
    errors: [],
    warnings: [],
    saved: true,
  }
}

function LocationProbe() {
  return <p data-testid="location">{useLocation().pathname}</p>
}

type Routes = Record<string, (init: RequestInit | undefined) => Response | undefined>

function renderEditor(url: string, routes: Routes = {}, auth = AUTH, queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const calls: { url: string; method: string; body: unknown }[] = []
  mockFetch((requested, init) => {
    const path = requested.replace('/api/v1', '')
    calls.push({ url: path, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : null })
    const custom = routes[`${init?.method ?? 'GET'} ${path}`]
    if (custom) return custom(init)
    if (path === '/copilot/status') return jsonResponse(200, { available: false, provider: null, model: null, daily_limit: 20 })
    if (path === '/datasources/ds1/logos') return jsonResponse(200, { origin: null, problem: null, logos: [] })
    if (path.startsWith('/reports/next-code')) return jsonResponse(200, { code: 8 })
    if (path === '/reports/validate') return jsonResponse(200, { valid: true, errors: [], warnings: [] })
    if (path === '/report-categories')
      return jsonResponse(200, { categories: [{ id: 'c1', name: 'Cadastros', report_count: 0, subcategories: [] }, { id: 'c2', name: 'Rescisão', report_count: 0, subcategories: [] }], uncategorized: 0 })
    if (path === '/datasources') return jsonResponse(200, [SOURCE])
    if (path === '/reports')
      return jsonResponse(200, [{ ...saved('r0', 'Ativos por departamento', {}), category: { id: 'c1', name: 'Cadastros', parent: null } }])
    if (path === '/datasources/ds1/catalog')
      return jsonResponse(200, { last_discovery: null, tables: [summary({}), DEPARTMENTS] })
    if (path === '/datasources/ds1/catalog/tables/t1') return jsonResponse(200, EMPLOYEES)
    if (path === '/datasources/ds1/catalog/tables/t2') return jsonResponse(200, DEPARTMENTS)
  })
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <MemoryRouter initialEntries={[url]}>
          <Routes>
            <Route path="/relatorios/novo" element={<NewReportPage />} />
            <Route path="/relatorios/novo/editor" element={<EditorPage />} />
            <Route path="/relatorios/:id/editar" element={<EditorPage />} />
          </Routes>
          <LocationProbe />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
  return calls
}

const tableHeaders = () =>
  within(screen.getByRole('article', { name: 'Folha do relatório' }))
    .queryAllByRole('button', { name: /^Coluna / })
    .map((th) => th.getAttribute('aria-label')?.replace('Coluna ', ''))

afterEach(() => vi.unstubAllGlobals())

describe('Editor: novo relatório', () => {
  it('assistente, incluir campos pelas ligações e o primeiro salvamento', async () => {
    const user = userEvent.setup()
    // Vindo da categoria “Cadastros”: é lá que ele nasce.
    const calls = renderEditor('/relatorios/novo?categoria=c1', {
      'POST /reports': (init) => {
        const body = JSON.parse(String(init?.body)) as { name: string; definition: unknown }
        return jsonResponse(201, saved('r9', body.name, body.definition))
      },
    })

    // Nome repetido (sem ligar para maiúsculas e acentos) é avisado na hora.
    // Só um banco com tabelas: a pergunta do banco é pulada; a tabela base se escolhe no editor.
    expect(await screen.findByText('Novo relatório')).toBeInTheDocument()
    await user.type(await screen.findByLabelText('Nome do relatório'), 'ATIVOS por departamento')
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))
    expect(screen.getByText('Já existe um relatório com esse nome. Escolha outro.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Nome do relatório'))
    await user.type(screen.getByLabelText('Nome do relatório'), 'Colaboradores por departamento')
    expect(screen.getByRole('heading', { name: 'Novo relatório', level: 1 })).toBeInTheDocument()
    expect(screen.getByText('Cadastros', { selector: 'p' })).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Categoria' })).not.toBeInTheDocument()
    // O código já vem com o próximo livre; repetido é avisado.
    const code = screen.getByRole('textbox', { name: 'Código' })
    await waitFor(() => expect(code).toHaveValue('008'))
    await user.clear(code)
    await user.type(code, '7')
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))
    expect(screen.getByText('O código 007 já é do relatório “Ativos por departamento” nesta pasta.')).toBeInTheDocument()
    await user.clear(code)
    await user.type(code, '12')
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))

    // O editor abre sem tabela base: ela é escolhida em “Relatório”, com busca.
    const fields = await screen.findByRole('complementary', { name: 'Campos disponíveis' })
    expect(within(fields).getByRole('button', { name: 'Escolher tabela base' })).toBeInTheDocument()
    expect(screen.getByText('Escolha a tabela base (em “Relatório”, à direita) para incluir campos.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Filtros/ })).toBeDisabled()
    const properties = screen.getByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).getByText('Nenhuma escolhida')).toBeInTheDocument()
    await user.click(within(properties).getByRole('button', { name: 'Escolher a tabela base' }))
    const picker = screen.getByRole('dialog', { name: 'Tabela base' })
    await user.type(within(picker).getByRole('searchbox', { name: 'Buscar tabela' }), 'colab')
    expect(within(picker).getAllByRole('button').map((b) => b.textContent)).toEqual([expect.stringContaining('Colaboradores')])
    await user.click(within(picker).getByRole('button', { name: /Colaboradores/ }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(within(properties).getByText('Colaboradores')).toBeInTheDocument()

    expect(await within(fields).findByRole('button', { name: 'Incluir “Matrícula” na tabela' })).toBeInTheDocument()
    expect(within(fields).queryByText('Foto')).not.toBeInTheDocument() // desligado no catálogo
    expect(screen.getByText('Arraste campos para cá, ou clique em “+” ao lado de um campo.')).toBeInTheDocument()

    await user.click(within(fields).getByRole('button', { name: 'Incluir “Nome completo” na tabela' }))
    await user.click(within(fields).getByRole('button', { name: /Departamento/, expanded: false }))
    await user.click(await within(fields).findByRole('button', { name: 'Incluir “Nome do departamento” na tabela' }))
    expect(tableHeaders()).toEqual(['Nome completo', 'Nome do departamento'])
    expect(within(fields).getByText('Nome completo já está na tabela')).toBeInTheDocument()

    // Salvar é direto: sem janela pedindo o que mudou.
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/relatorios/r9/editar'))
    const created = calls.find((c) => c.method === 'POST' && c.url === '/reports')?.body as {
      code: number
      name: string
      note: string
      category_id: string | null
      definition: Definition
    }
    expect(created.name).toBe('Colaboradores por departamento')
    expect(created.category_id).toBe('c1')
    expect(created.code).toBe(12)
    expect(created.note).toBeNull()
    expect(created.definition.data.datasets[0]?.joins).toEqual([
      { key: 'departamento', source: 'root', via: ['department_id'], table: { schema: 'hr', table: 'departments' } },
    ])
    // O editor continua o mesmo (sem recarregar): colunas e o desfazer seguem lá.
    expect(screen.getByText('Tudo salvo')).toBeInTheDocument()
    expect(tableHeaders()).toEqual(['Nome completo', 'Nome do departamento'])
    // Sem setas de desfazer/refazer no topo; o Ctrl+Z continua valendo.
    expect(screen.queryByRole('button', { name: 'Desfazer' })).not.toBeInTheDocument()
    await user.keyboard('{Control>}z{/Control}')
    expect(tableHeaders()).toEqual(['Nome completo'])
    // “Sair do editor” volta para a pasta do relatório (a lista), não para a tela de rodar.
    expect(screen.getByRole('link', { name: 'Sair do editor' })).toHaveAttribute('href', '/relatorios?categoria=c1')
  })

  it('sem tabela base ou sem nenhum campo, não salva', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/novo?categoria=c1')
    await user.type(await screen.findByLabelText('Nome do relatório'), 'Vazio')
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))
    await user.click(await screen.findByRole('button', { name: 'Salvar' }))
    expect(screen.getByText('Escolha a tabela base (em “Relatório”, à direita).', { selector: 'li' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Escolher tabela base' }))
    await user.click(within(screen.getByRole('dialog', { name: 'Tabela base' })).getByRole('button', { name: /Colaboradores/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(screen.getByText('Inclua pelo menos um campo na tabela.', { selector: 'li' })).toBeInTheDocument()
  })

  it('trocar a tabela base com o relatório montado pede confirmação e dá para desfazer', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', { 'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)) })
    await waitFor(() => expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador']))
    const properties = screen.getByRole('complementary', { name: 'Propriedades' })
    await user.click(within(properties).getByRole('button', { name: 'Trocar a tabela base' }))
    await user.click(within(screen.getByRole('dialog', { name: 'Tabela base' })).getByRole('button', { name: /Departamentos/ }))

    const confirm = screen.getByRole('dialog', { name: 'Trocar a tabela base para “Departamentos”?' })
    expect(within(confirm).getByText(/montados a partir de “Colaboradores” serão removidos/)).toBeInTheDocument()
    await user.click(within(confirm).getByRole('button', { name: 'Trocar a tabela base' }))
    expect(await screen.findByText('Tabela base: “Departamentos”. Cada linha do relatório é um registro dela.')).toBeInTheDocument()
    expect(tableHeaders()).toEqual([])
    expect(screen.getByRole('button', { name: /^Filtros$/ })).toBeInTheDocument() // o filtro saiu junto

    await user.keyboard('{Control>}z{/Control}')
    expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador'])
    await user.click(screen.getByRole('button', { name: /^Filtros\s*1$/ }))
    await user.click(screen.getByRole('tab', { name: /Condições fixas/ }))
    expect(screen.getByRole('listitem', { name: 'Condição: Nome completo' })).toBeInTheDocument()
  })
})

describe('Editor: gráfico', () => {
  it('sem agrupamento explica; agrupado, entra com a quantidade e muda pelo painel', async () => {
    const user = userEvent.setup()
    const grouped = existing()
    grouped.data.datasets[0]!.group_by = ['matricula']
    renderEditor('/relatorios/r1/editar', { 'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)) })
    await waitFor(() => expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador']))
    await user.click(screen.getByRole('button', { name: 'Adicionar no corpo' }))
    await user.click(screen.getByRole('menuitem', { name: 'Gráfico' }))
    expect(screen.getByText(/agrupe a tabela antes/)).toBeInTheDocument()
    cleanup()

    renderEditor('/relatorios/r2/editar', { 'GET /reports/r2': () => jsonResponse(200, saved('r2', 'Por matrícula', grouped, 1)) })
    await waitFor(() => expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador']))
    await user.click(screen.getByRole('button', { name: 'Adicionar no corpo' }))
    await user.click(screen.getByRole('menuitem', { name: 'Gráfico' }))
    const properties = screen.getByRole('complementary', { name: 'Propriedades' })
    await user.selectOptions(within(properties).getByLabelText('Tipo de gráfico'), 'Pizza')
    await user.type(within(properties).getByLabelText('Título (opcional)'), 'Por matrícula')
    expect(screen.getByText('Quantidade por Matrícula · valores de exemplo; os de verdade aparecem na pré-visualização')).toBeInTheDocument()
  })
})

const ERP = { id: 'ds2', name: 'Folha', kind_label: 'SQL Server', database: 'erp_demo', discovered_at: '2026-09-01T00:00:00Z' }
const CAD_PES: TableDetail = {
  ...summary({ id: 's1', schema_name: 'erp', name: 'cad_pes', label: null, description: 'Cadastro de colaboradores' }),
  columns: [column({ id: 's1c1', name: 'nr_mat', label: 'Matrícula', logical_type: 'integer' })],
  references: [],
  referenced_by: [],
  external_references: [],
}

describe('Editor: mais de um banco de dados', () => {
  it('pergunta o banco ao criar, mostra a tabela pelo nome no banco e troca o banco nas propriedades', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/novo?categoria=c1', {
      'GET /datasources': () => jsonResponse(200, [SOURCE, ERP]),
      'GET /datasources/ds2/catalog': () => jsonResponse(200, { last_discovery: null, tables: [CAD_PES] }),
      'GET /datasources/ds2/catalog/tables/s1': () => jsonResponse(200, CAD_PES),
    })
    await user.type(await screen.findByLabelText('Nome do relatório'), 'Fichas do ERP')
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))
    expect(screen.getByText('Escolha o banco de dados.')).toBeInTheDocument()
    await user.selectOptions(screen.getByRole('combobox', { name: 'Banco de dados' }), 'Folha (SQL Server · erp_demo)')
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))

    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).getByText('Folha')).toBeInTheDocument()
    await user.click(within(properties).getByRole('button', { name: 'Escolher a tabela base' }))
    const picker = screen.getByRole('dialog', { name: 'Tabela base' })
    // Nome no banco em destaque, a descrição ao lado; a busca acha pelos dois.
    const row = await within(picker).findByRole('button', { name: /cad_pes/ })
    expect(row).toHaveTextContent('cad_pesCadastro de colaboradores')
    const search = within(picker).getByRole('searchbox', { name: 'Buscar tabela' })
    await user.type(search, 'cad_pes')
    expect(within(picker).getByRole('button', { name: /cad_pes/ })).toBeInTheDocument()
    await user.clear(search)
    await user.type(search, 'colaboradores')
    await user.click(within(picker).getByRole('button', { name: /cad_pes/ }))
    expect(within(properties).getByTitle('cad_pes · Cadastro de colaboradores')).toBeInTheDocument()
    const fields = screen.getByRole('complementary', { name: 'Campos disponíveis' })
    expect(await within(fields).findByTitle('cad_pes · Cadastro de colaboradores')).toBeInTheDocument()

    // Trocar o banco: a tabela base volta a ficar por escolher (com confirmação; dá para desfazer).
    await user.click(within(properties).getByRole('button', { name: 'Trocar o banco de dados' }))
    await user.click(within(screen.getByRole('dialog', { name: 'Banco de dados' })).getByRole('button', { name: /RH Demo/ }))
    await user.click(
      within(screen.getByRole('dialog', { name: 'Trocar o banco de dados para “RH Demo”?' })).getByRole('button', {
        name: 'Trocar o banco de dados',
      }),
    )
    expect(await screen.findByText('Banco de dados: “RH Demo”. Agora escolha a tabela base.')).toBeInTheDocument()
    expect(within(properties).getByText('RH Demo')).toBeInTheDocument()
    expect(within(properties).getByText('Nenhuma escolhida')).toBeInTheDocument()
    await user.keyboard('{Control>}z{/Control}')
    expect(within(properties).getByText('Folha')).toBeInTheDocument()
    expect(within(properties).getByTitle('cad_pes · Cadastro de colaboradores')).toBeInTheDocument()
  })

  it('formato Planilha do Excel: o editor mostra a grade, sem a folha nem o título', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/novo?categoria=c1')
    await user.type(await screen.findByLabelText('Nome do relatório'), 'Planilha de colaboradores')
    const formats = screen.getByRole('radiogroup', { name: 'Formato' })
    expect(within(formats).getByRole('radio', { name: /Folha A4/ })).toHaveAttribute('aria-checked', 'true')
    await user.click(within(formats).getByRole('radio', { name: /Planilha do Excel/ }))
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))
    expect(await screen.findByRole('region', { name: 'Planilha do relatório' })).toBeInTheDocument()
    expect(screen.queryByRole('article', { name: 'Folha do relatório' })).not.toBeInTheDocument()
    expect(screen.queryByText('Planilha de colaboradores', { selector: 'h1, h2, [role="heading"]' })).not.toBeInTheDocument()
    const properties = screen.getByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).getByRole('button', { name: /Configurações da página.*Planilha do Excel/ })).toBeInTheDocument()
  })

  it('com um banco só, não há o que escolher nem trocar', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/novo?categoria=c1')
    await user.type(await screen.findByLabelText('Nome do relatório'), 'Um banco')
    expect(screen.queryByRole('combobox', { name: 'Banco de dados' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Abrir o editor' }))
    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).getByText('RH Demo')).toBeInTheDocument()
    expect(within(properties).queryByRole('button', { name: 'Trocar o banco de dados' })).not.toBeInTheDocument()
  })
})

function existing(): Definition {
  const definition = newDefinition({ sourceId: 'ds1', root: { schema: 'hr', table: 'employees' }, title: 'Ativos' })
  const dataset = definition.data.datasets[0]!
  dataset.fields = [
    { key: 'matricula', ref: { table: 'root', column: 'registration_number' } },
    { key: 'nome', ref: { table: 'root', column: 'full_name' } },
  ]
  dataset.filter = {
    type: 'group',
    op: 'and',
    items: [{ type: 'condition', field: { table: 'root', column: 'full_name' }, operator: 'contains', value: 'Silva' }],
  }
  dataset.aggregates = [{ key: 'quantidade', fn: 'count' }]
  const table = definition.layout.body[1]
  if (table?.type === 'data_table') table.columns = [{ key: 'matricula' }, { key: 'nome', title: 'Colaborador' }]
  return definition
}

describe('Editor: novo relatório fora de uma pasta', () => {
  it('explica que ele nasce numa pasta e leva até elas', async () => {
    renderEditor('/relatorios/novo')
    expect(await screen.findByText(/Todo relatório fica numa pasta/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver as pastas' })).toHaveAttribute('href', '/relatorios')
    expect(screen.queryByLabelText('Nome do relatório')).not.toBeInTheDocument()
  })

  it('numa categoria com subcategorias, leva a escolher uma delas', async () => {
    renderEditor('/relatorios/novo?categoria=c3', {
      'GET /report-categories': () =>
        jsonResponse(200, {
          categories: [
            { id: 'c3', name: 'Colaborador', report_count: 0, subcategories: [{ id: 's1', name: 'Documentos', report_count: 0 }] },
          ],
        }),
    })
    expect(await screen.findByText(/“Colaborador” tem subcategorias/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Documentos' })).toHaveAttribute('href', '/relatorios/novo?categoria=s1')
  })
})

describe('Editor: depois de salvar', () => {
  it('as perguntas e versões guardadas do relatório ficam velhas na hora (abrir mostra o filtro novo)', async () => {
    const user = userEvent.setup()
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    // O que a tela de rodar e o histórico guardaram antes de editar.
    queryClient.setQueryData(['reports', 'r1', 'questions', 'current'], [])
    queryClient.setQueryData(['reports', 'r1', 'versions'], [])
    renderEditor(
      '/relatorios/r1/editar',
      {
        'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
        'POST /reports/r1/versions': (init) => jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
      },
      AUTH,
      queryClient,
    )
    await user.click(await screen.findByRole('button', { name: 'Coluna Matrícula' }))
    await user.click(within(screen.getByRole('complementary', { name: 'Propriedades' })).getByRole('button', { name: 'Remover coluna' }))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Versão 4 salva.')).toBeInTheDocument()
    expect(queryClient.getQueryState(['reports', 'r1', 'questions', 'current'])?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(['reports', 'r1', 'versions'])?.isInvalidated).toBe(true)
    // O detalhe é o que acabou de ser salvo (não precisa buscar de novo).
    expect(queryClient.getQueryState(['reports', 'r1'])?.isInvalidated).toBe(false)
  })
})

describe('Editor: código e pasta do relatório', () => {
  it('ficam só no topo: as propriedades não mudam código nem categoria', async () => {
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3, 1)),
    })
    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).getByLabelText('Nome do relatório')).toHaveValue('Ativos')
    expect(within(properties).queryByRole('textbox', { name: 'Código' })).not.toBeInTheDocument()
    expect(within(properties).queryByRole('combobox', { name: 'Categoria' })).not.toBeInTheDocument()
    expect(screen.getByText('001')).toBeInTheDocument() // no topo, antes do nome
  })

  it('“Ver tabelas do banco” lista as tabelas e, ao abrir uma, os campos com as chaves em destaque', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3, 1)),
      'GET /datasources/ds1/catalog/tables/t1': () =>
        jsonResponse(200, { ...EMPLOYEES, columns: [column({ id: 'c0', name: 'id', logical_type: 'integer', primary_key: true }), column({ id: 'c9', name: 'department_id', logical_type: 'integer' }), ...EMPLOYEES.columns] }),
    })
    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    await user.click(within(properties).getByRole('button', { name: /Ver tabelas do banco/ }))
    const dialog = screen.getByRole('dialog', { name: 'Tabelas de RH Demo' })
    // Uma lista só, pelo nome original (departments antes de employees), com o amigável ao lado.
    const tables = await within(dialog).findByRole('list', { name: 'Tabelas' })
    expect(within(tables).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'hr.departmentsDepartamentos3 campos',
      'hr.employeesColaboradores3 campos',
    ])
    await user.click(within(dialog).getByRole('button', { name: /employees/ }))
    const columns = await within(dialog).findByRole('list', { name: 'Campos de employees' })
    const rows = within(columns).getAllByRole('listitem')
    // As chaves só pela cor (e o que são, ao passar o mouse); sem selos escritos.
    expect(rows.map((row) => row.getAttribute('aria-label')).slice(0, 3)).toEqual(['id (Chave primária)', 'department_id (Liga com Departamentos)', 'registration_number'])
    expect(rows[0]).toHaveClass('bg-amber-50')
    expect(within(columns).queryByText('Chave primária')).not.toBeInTheDocument()
    expect(rows[2]).toHaveTextContent('registration_numberMatrícula')

    // Busca pelo nome.
    await user.type(within(dialog).getByRole('textbox', { name: 'Buscar tabela' }), 'depart')
    expect(within(dialog).queryByRole('button', { name: /employees/ })).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: /departments/ })).toBeInTheDocument()
  })

  it('orientação e margens ficam em “Configurações da página”', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3, 1)),
    })
    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).queryByLabelText('Orientação')).not.toBeInTheDocument()
    await user.click(within(properties).getByRole('button', { name: /Configurações da página/ }))
    const dialog = screen.getByRole('dialog', { name: 'Configurações da página' })
    await user.selectOptions(within(dialog).getByLabelText('Orientação'), 'landscape')
    await user.click(within(dialog).getByRole('button', { name: 'Pronto' }))
    expect(within(properties).getByRole('button', { name: /Configurações da página.*Paisagem/ })).toBeInTheDocument()
    expect(screen.getByText('Alterações não salvas')).toBeInTheDocument()
  })

  it('tamanho da letra, como no Word (a folha acompanha)', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3, 1)),
    })
    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    await user.click(within(properties).getByRole('button', { name: /Configurações da página/ }))
    const dialog = screen.getByRole('dialog', { name: 'Configurações da página' })
    expect(within(dialog).getByLabelText('Tamanho da letra')).toHaveValue('9')
    await user.selectOptions(within(dialog).getByLabelText('Tamanho da letra'), '11')
    await user.click(within(dialog).getByRole('button', { name: 'Pronto' }))
    expect(within(properties).getByRole('button', { name: /Configurações da página.*letra 11/ })).toBeInTheDocument()
    const sheet = screen.getByRole('article', { name: 'Folha do relatório' })
    expect(Number(sheet.querySelector<HTMLElement>(':scope > div')!.style.zoom)).toBeCloseTo(11 / 9, 3)
  })

  it('marca d’água com a logo da empresa vinda do banco, escolhendo qual (sem logo no banco, explica)', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3, 1)),
      'POST /reports/r1/versions': (init) => jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })
    const properties = await screen.findByRole('complementary', { name: 'Propriedades' })
    await user.click(within(properties).getByRole('button', { name: /Configurações da página/ }))
    let dialog = screen.getByRole('dialog', { name: 'Configurações da página' })
    expect(await within(dialog).findByText(/Este banco não tem uma tabela com a logo da empresa/)).toBeInTheDocument()
    expect(within(dialog).getByRole('checkbox', { name: 'Logo da empresa como marca d’água' })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'Pronto' }))

    // Com a tabela de logos no banco: uma logo por empresa, dá para escolher qual vai como marca d’água.
    cleanup()
    const again = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3, 1)),
      'GET /datasources/ds1/logos': () =>
        jsonResponse(200, {
          origin: 'erp.cad_logo',
          problem: null,
          logos: [
            { key: '1', label: 'Aurora', image_id: 'img1' },
            { key: '2', label: 'Boreal', image_id: 'img2' },
          ],
        }),
      'POST /reports/r1/versions': (init) => jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })
    const panel = await screen.findByRole('complementary', { name: 'Propriedades' })
    await user.click(within(panel).getByRole('button', { name: /Configurações da página/ }))
    dialog = screen.getByRole('dialog', { name: 'Configurações da página' })
    const toggle = within(dialog).getByRole('checkbox', { name: 'Logo da empresa como marca d’água' })
    await waitFor(() => expect(toggle).toBeEnabled())
    await user.click(toggle)
    await user.selectOptions(await within(dialog).findByLabelText('Logo'), 'img2')
    await user.selectOptions(within(dialog).getByLabelText('Intensidade'), '25')
    await user.selectOptions(within(dialog).getByLabelText('Tamanho'), '90')
    await user.click(within(dialog).getByRole('button', { name: 'Pronto' }))
    expect(within(panel).getByRole('button', { name: /Configurações da página.*marca d’água/ })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Salvar/ }))
    await waitFor(() =>
      expect(again.find((c) => c.method === 'POST' && c.url === '/reports/r1/versions')?.body).toMatchObject({
        definition: { page: { watermark: { image_id: 'img2', opacity_pct: 25, width_pct: 90 } } },
      }),
    )
    expect(calls.some((c) => c.url === '/reports/r1/versions')).toBe(false)
  })
})

describe('Editor: relatório existente', () => {
  it('mostra o que ainda não aparece, remove, desfaz e salva uma versão', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
      'POST /reports/r1/versions': (init) =>
        jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })

    await waitFor(() => expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador']))
    // O filtro fica só no botão “Filtros” (com a contagem), não numa faixa acima da folha.
    expect(screen.getByRole('button', { name: /^Filtros\s*1$/ })).toBeInTheDocument()
    expect(screen.queryByText(/Mostrando Colaboradores/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salvar' })).toBeDisabled() // nada mudou

    await user.click(screen.getByRole('button', { name: 'Coluna Matrícula' }))
    const properties = screen.getByRole('complementary', { name: 'Propriedades' })
    expect(within(properties).getByText('Colaboradores › Matrícula')).toBeInTheDocument()
    await user.click(within(properties).getByRole('button', { name: 'Remover coluna' }))
    expect(tableHeaders()).toEqual(['Colaborador'])
    expect(screen.getByText('Alterações não salvas')).toBeInTheDocument()

    await user.keyboard('{Control>}z{/Control}')
    expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador'])
    await user.keyboard('{Control>}y{/Control}')
    expect(tableHeaders()).toEqual(['Colaborador'])

    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Versão 4 salva.')).toBeInTheDocument()
    const save = calls.find((c) => c.url === '/reports/r1/versions')?.body as { base_version: number; definition: Definition }
    expect(save.base_version).toBe(3)
    expect(save.definition.data.datasets[0]?.filter).toEqual(existing().data.datasets[0]?.filter) // mantido
    expect(save.definition.data.datasets[0]?.aggregates).toEqual([{ key: 'quantidade', fn: 'count' }])
    expect(save.definition.data.datasets[0]?.fields.map((f) => f.key)).toEqual(['nome'])
    // O aviso some sozinho depois de uns 4 s.
    await waitForElementToBeRemoved(() => screen.queryByText('Versão 4 salva.'), { timeout: 5000 })
  }, 10_000)

  it('conflito: outra pessoa salvou antes, e as mudanças vão para uma cópia', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
      'POST /reports/r1/versions': () =>
        jsonResponse(409, {
          error: {
            code: 'version_conflict',
            message: 'Bia salvou a versão 4 em 29/09 às 14:32, depois da versão 3 que você abriu.',
            details: { current_version: 4 },
          },
        }),
      'POST /reports': (init) =>
        jsonResponse(201, saved('r2', JSON.parse(String(init?.body)).name, JSON.parse(String(init?.body)).definition)),
    })
    await user.click(await screen.findByRole('button', { name: 'Coluna Colaborador' }))
    await user.clear(screen.getByLabelText('Título da coluna'))
    await user.type(screen.getByLabelText('Título da coluna'), 'Nome')
    expect(tableHeaders()).toEqual(['Matrícula', 'Nome'])

    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    const conflict = await screen.findByRole('dialog', { name: 'Outra pessoa salvou este relatório' })
    expect(within(conflict).getByText(/Bia salvou a versão 4/)).toBeInTheDocument()
    expect(within(conflict).getByLabelText('Salvar as suas mudanças como um relatório novo')).toHaveValue('Ativos (cópia)')
    await user.click(within(conflict).getByRole('button', { name: 'Salvar como cópia' }))

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/relatorios/r2/editar'))
    expect(screen.getByText('As suas mudanças foram salvas em “Ativos (cópia)”.')).toBeInTheDocument()
    expect(tableHeaders()).toEqual(['Matrícula', 'Nome'])
  })

  it('pré-visualiza o documento com dados reais', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
      'POST /reports/preview': () =>
        jsonResponse(200, {
          schema_version: 1,
          generated_at: '2026-09-29T13:00:00-03:00',
          page: { size: 'A4', orientation: 'portrait', margins_mm: [20, 15, 20, 15] },
          parameters: [],
          header: [],
          body: [{ type: 'paragraph', align: 'left', content: [{ text: 'Dados de verdade', marks: [] }] }],
          footer: [],
          report: null,
          debug: null,
        }),
    })
    await user.click(await screen.findByRole('button', { name: 'Pré-visualizar' }))
    expect(await screen.findByText('Dados de verdade')).toBeInTheDocument()
    expect(calls.find((c) => c.url === '/reports/preview')?.body).toMatchObject({ definition: existing(), values: {} })
    // Sem acesso técnico (query:debug): sem “Query” e sem “detalhes técnicos” na prévia.
    expect(screen.queryByRole('checkbox', { name: /Mostrar detalhes técnicos/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Query/ })).not.toBeInTheDocument()
    // Só “Pré-visualizar” refaz a prévia: sem “Alterar respostas” nem “Rodar de novo”.
    expect(screen.queryByRole('button', { name: 'Alterar respostas' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rodar de novo' })).not.toBeInTheDocument()
  })

  it('“Query”, ao lado do histórico, mostra o SQL gerado sem rodar o relatório', async () => {
    const user = userEvent.setup()
    const calls = renderEditor(
      '/relatorios/r1/editar',
      {
        'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
        'POST /reports/sql': () =>
          jsonResponse(200, [
            {
              dataset: 'colaboradores',
              data_source: 'RH Demo',
              dialect: 'postgresql',
              queries: [{ kind: 'detail', sql: 'SELECT 1', params: [{ name: 'p_nome', value: null }] }],
            },
          ]),
      },
      authenticatedAuth(['datasource:read', 'report:run', 'report:create', 'report:edit', 'query:debug']),
    )
    await waitFor(() => expect(screen.getByRole('button', { name: /Query/ })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: /Query/ }))
    const dialog = screen.getByRole('dialog', { name: 'Query' })
    expect(await within(dialog).findByText('SELECT 1')).toBeInTheDocument()
    expect(within(dialog).getByText('informado na tela de entrada')).toBeInTheDocument()
    expect(calls.find((c) => c.url === '/reports/sql')?.body).toEqual(existing())
    expect(calls.some((c) => c.url === '/reports/preview')).toBe(false)
    await user.click(within(dialog).getByRole('button', { name: 'Fechar query' }))
    expect(screen.queryByRole('dialog', { name: 'Query' })).not.toBeInTheDocument()
  })

  it('Copilot: a bolinha abre a conversa por cima, aplica a proposta como versão nova e fecha', async () => {
    const user = userEvent.setup()
    const landscape = { ...existing(), page: { ...existing().page, orientation: 'landscape' } }
    const proposal = { id: 'p1', status: 'pending', summaries: ['Folha deitada (paisagem)'], base_version: 3, result_version: null }
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
      'GET /copilot/status': () => jsonResponse(200, { available: true, provider: 'IA de teste', model: 'fake', daily_limit: 20 }),
      'POST /copilot/conversations': () => jsonResponse(200, { id: 'c1', report_id: 'r1', messages: [] }),
      'POST /copilot/conversations/c1/messages': () =>
        jsonResponse(200, {
          question: { id: 'm1', role: 'user', content: 'Deixe a folha deitada', kind: null, created_at: '2026-10-05T12:00:00Z', proposal: null },
          answer: { id: 'm2', role: 'assistant', content: 'Deito a folha.', kind: 'proposal', created_at: '2026-10-05T12:00:00Z', proposal },
          definition: landscape,
          remaining_today: 19,
        }),
      'POST /copilot/proposals/p1/apply': () =>
        jsonResponse(200, { proposal: { ...proposal, status: 'applied', result_version: 4 }, version: 4, definition: landscape }),
    })
    await user.click(await screen.findByRole('button', { name: 'Abrir o Copilot' }))
    const panel = screen.getByRole('dialog', { name: 'Copilot' })
    // Abre por cima: as propriedades continuam no lugar.
    expect(screen.getByRole('complementary', { name: 'Propriedades' })).toBeInTheDocument()
    await within(panel).findByText('Como posso ajudar?')
    await user.type(within(panel).getByLabelText('O que você quer mudar no relatório?'), 'Deixe a folha deitada{Enter}')
    const card = await within(panel).findByRole('group', { name: 'Proposta do Copilot' })
    // O pedido leva o documento do editor e a versão aberta.
    expect(calls.find((c) => c.url === '/copilot/conversations/c1/messages')?.body).toEqual({
      message: 'Deixe a folha deitada',
      definition: existing(),
      base_version: 3,
    })
    await user.click(within(card).getByRole('button', { name: 'Aplicar' }))
    expect(await screen.findByText('Versão 4 salva com o Copilot.')).toBeInTheDocument()
    expect(screen.getByText('Tudo salvo')).toBeInTheDocument()
    await user.click(within(panel).getByRole('button', { name: 'Fechar o Copilot' }))
    expect(screen.queryByRole('dialog', { name: 'Copilot' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Abrir o Copilot' })).toHaveFocus()
    // Reabrir mostra a mesma conversa (sem abrir outra no servidor); Esc fecha.
    await user.click(screen.getByRole('button', { name: 'Abrir o Copilot' }))
    expect(within(screen.getByRole('dialog', { name: 'Copilot' })).getByText('Aplicada (versão 4).')).toBeInTheDocument()
    expect(calls.filter((c) => c.url === '/copilot/conversations')).toHaveLength(1)
    await user.click(within(screen.getByRole('dialog', { name: 'Copilot' })).getByLabelText('O que você quer mudar no relatório?'))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Copilot' })).not.toBeInTheDocument()
    // Salvar depois parte da versão 4.
    expect(screen.getByRole('button', { name: /Salvar/ })).toBeDisabled()
  })
})

describe('Editor: filtros e parâmetros', () => {
  it('condição fixa com valor da lista do banco e parâmetro de entrada com opções', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => {
        const definition = existing()
        delete definition.data.datasets[0]!.filter
        return jsonResponse(200, saved('r1', 'Ativos', definition, 3))
      },
      'GET /datasources/ds1/catalog/columns/d1/values': () =>
        jsonResponse(200, { values: ['Comercial', 'Financeiro', 'Vendas'], truncated: false }),
      'POST /reports/r1/versions': (init) =>
        jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })

    await waitFor(() => expect(screen.getByRole('button', { name: /^Filtros/ })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: /^Filtros/ }))
    const panel = screen.getByRole('dialog', { name: 'Filtros' })
    expect(within(panel).getByRole('tab', { name: /Parâmetros de entrada/ })).toHaveAttribute('aria-selected', 'true')
    expect(within(panel).getByText('Nenhum parâmetro de entrada.')).toBeInTheDocument()
    expect(within(panel).queryByText(/Resumo/)).not.toBeInTheDocument()

    // Condição fixa: campo pelo caminho das ligações, valor escolhido da lista do banco. O “+”
    // fica na barra das abas.
    await user.click(within(panel).getByRole('tab', { name: /Condições fixas/ }))
    await user.click(within(panel).getByRole('button', { name: 'Condição' }))
    let picker = screen.getByRole('dialog', { name: 'Filtrar por qual campo?' })
    await user.click(within(picker).getByRole('button', { name: /Departamento/, expanded: false }))
    await user.click(await within(picker).findByRole('button', { name: 'Escolher “Nome do departamento”' }))

    const condition = within(panel).getByRole('listitem', { name: 'Condição: Nome do departamento' })
    expect(within(condition).getByRole('combobox')).toHaveValue('equals')
    expect(within(condition).queryByRole('checkbox')).not.toBeInTheDocument() // condição fixa ninguém informa
    await user.click(within(condition).getByRole('button', { name: 'Escolher da lista' }))
    const values = await screen.findByRole('dialog', { name: 'Valores de “Nome do departamento”' })
    await user.click(await within(values).findByRole('button', { name: 'Financeiro' }))
    expect(within(condition).getByLabelText('Valor de Nome do departamento')).toHaveValue('Financeiro')
    expect(screen.getByRole('button', { name: /^Filtros\s*1$/ })).toBeInTheDocument()
    await user.click(within(condition).getByRole('button', { name: 'Remover condição' }))

    // Parâmetro de entrada: a pessoa informa o departamento; a lista de opções vem do banco.
    await user.click(within(panel).getByRole('tab', { name: /Parâmetros de entrada/ }))
    await user.click(within(panel).getByRole('button', { name: 'Parâmetro' }))
    picker = screen.getByRole('dialog', { name: 'Qual campo a pessoa vai informar?' })
    await user.click(within(picker).getByRole('button', { name: /Departamento/, expanded: false }))
    await user.click(await within(picker).findByRole('button', { name: 'Escolher “Nome do departamento”' }))
    const question = within(panel).getByRole('listitem', { name: 'Parâmetro de entrada: Nome do departamento' })
    // Uma linha: nome na tela, o que filtra, obrigatório; o resto fica no menu “⋯”.
    expect(within(question).getByRole('switch', { name: 'Obrigatório: Nome do departamento' })).not.toBeChecked()
    await user.clear(within(question).getByLabelText('Nome na tela'))
    await user.type(within(question).getByLabelText('Nome na tela'), 'Departamento')
    await user.click(within(question).getByRole('button', { name: 'Mais ações: Nome do departamento' }))
    // Esc fecha só o menu, não a janela dos filtros.
    await user.keyboard('{Escape}')
    expect(within(question).queryByRole('menu')).not.toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Filtros' })).toBeInTheDocument()
    expect(within(question).queryByRole('menuitem', { name: /lista/ })).not.toBeInTheDocument()
    // A coluna “Campo”, entre “Filtra” e “Obrigatório”: livre ou lista.
    await user.click(within(question).getByRole('button', { name: 'Campo de Nome do departamento: Livre. Alterar' }))
    const options = screen.getByRole('dialog', { name: 'Campo “Departamento”' })
    expect(within(options).queryByText('A pessoa responde')).not.toBeInTheDocument()
    await user.click(within(options).getByRole('radio', { name: 'Lista' }))
    await user.click(within(options).getByRole('button', { name: 'Trazer os valores do banco' }))
    expect(await within(options).findByText(/3 valores trazidos do banco/)).toBeInTheDocument()
    await user.clear(within(options).getByLabelText('Nome da opção 3'))
    await user.type(within(options).getByLabelText('Nome da opção 3'), 'Time de vendas')
    await user.click(within(options).getByRole('button', { name: 'Pronto' }))
    expect(within(question).getByRole('button', { name: 'Campo de Nome do departamento: Lista (3 opções). Alterar' })).toBeInTheDocument()
    await user.click(within(panel).getByRole('button', { name: 'Concluir' }))
    expect(screen.queryByRole('dialog', { name: 'Filtros' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Versão 4 salva.')).toBeInTheDocument()
    const body = calls.find((c) => c.url === '/reports/r1/versions')?.body as { definition: Definition }
    expect(body.definition.data.datasets[0]?.filter).toEqual({
      type: 'group',
      op: 'and',
      items: [{ type: 'condition', field: { table: 'departamento', column: 'name' }, operator: 'equals', param: 'nome_do_departamento' }],
    })
    expect(body.definition.data.datasets[0]?.joins?.map((j) => j.key)).toEqual(['departamento'])
    expect(body.definition.data.parameters).toEqual([
      {
        key: 'nome_do_departamento',
        label: 'Departamento',
        type: 'text',
        required: false,
        multiple: false,
        options: [
          { value: 'Comercial', label: 'Comercial' },
          { value: 'Financeiro', label: 'Financeiro' },
          { value: 'Vendas', label: 'Time de vendas' },
        ],
      },
    ])
  })

  it('filtra por um cálculo do relatório (anos de casa acima de 5), sem a coluna dele', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => {
        const definition = existing()
        delete definition.data.datasets[0]!.filter
        definition.data.datasets[0]!.calculated = [
          {
            key: 'anos',
            label: 'Anos de casa',
            expr: { fn: 'years_between', args: [{ field: { table: 'root', column: 'admission_date' } }, { fn: 'today', args: [] }] },
          },
        ]
        return jsonResponse(200, saved('r1', 'Ativos', definition, 3))
      },
      'POST /reports/r1/versions': (init) => jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })
    await waitFor(() => expect(screen.getByRole('button', { name: /^Filtros/ })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: /^Filtros/ }))
    const panel = screen.getByRole('dialog', { name: 'Filtros' })
    await user.click(within(panel).getByRole('tab', { name: /Condições fixas/ }))
    await user.click(within(panel).getByRole('button', { name: 'Condição' }))
    const picker = screen.getByRole('dialog', { name: 'Filtrar por qual campo?' })
    await user.click(within(within(picker).getByRole('list', { name: 'Cálculos do relatório' })).getByRole('button', { name: 'Escolher “Anos de casa”' }))
    const condition = within(panel).getByRole('listitem', { name: 'Condição: Anos de casa' })
    await user.selectOptions(within(condition).getByRole('combobox'), 'greater_than')
    await user.type(within(condition).getByLabelText('Valor de Anos de casa'), '5')
    await user.click(within(panel).getByRole('button', { name: 'Concluir' }))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Versão 4 salva.')).toBeInTheDocument()
    const body = calls.find((c) => c.url === '/reports/r1/versions')?.body as { definition: Definition }
    expect(body.definition.data.datasets[0]?.filter).toEqual({
      type: 'group',
      op: 'and',
      items: [{ type: 'condition', calc: 'anos', operator: 'greater_than', value: 5 }],
    })
    expect(body.definition.data.datasets[0]?.calculated?.map((c) => c.key)).toEqual(['anos'])
  })

  it('filtro de data relativa: admitidos há até 90 dias (acompanha o dia em que roda)', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => {
        const definition = existing()
        delete definition.data.datasets[0]!.filter
        return jsonResponse(200, saved('r1', 'Ativos', definition, 3))
      },
      'POST /reports/r1/versions': (init) => jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })
    await waitFor(() => expect(screen.getByRole('button', { name: /^Filtros/ })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: /^Filtros/ }))
    const panel = screen.getByRole('dialog', { name: 'Filtros' })
    await user.click(within(panel).getByRole('tab', { name: /Condições fixas/ }))
    await user.click(within(panel).getByRole('button', { name: 'Condição' }))
    const picker = screen.getByRole('dialog', { name: 'Filtrar por qual campo?' })
    await user.click(await within(picker).findByRole('button', { name: 'Escolher “Data de admissão”' }))
    const condition = within(panel).getByRole('listitem', { name: 'Condição: Data de admissão' })
    await user.selectOptions(within(condition).getByRole('combobox', { name: 'Como comparar Data de admissão' }), 'greater_or_equal')
    await user.selectOptions(within(condition).getByRole('combobox', { name: 'Valor de Data de admissão: qual data' }), 'Há … dias')
    const days = within(condition).getByLabelText('Valor de Data de admissão: quantos dias')
    await user.clear(days)
    await user.type(days, '90')
    expect(days).toHaveValue('90')
    await user.click(within(panel).getByRole('button', { name: 'Concluir' }))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Versão 4 salva.')).toBeInTheDocument()
    const body = calls.find((c) => c.url === '/reports/r1/versions')?.body as { definition: Definition }
    expect(body.definition.data.datasets[0]?.filter?.items).toEqual([
      { type: 'condition', field: { table: 'root', column: 'admission_date' }, operator: 'greater_or_equal', value: { relative: 'today', days: -90 } },
    ])
  })

  it('não salva com filtro incompleto', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
    })
    await waitFor(() => expect(screen.getByRole('button', { name: /^Filtros/ })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: /^Filtros/ }))
    await user.click(screen.getByRole('tab', { name: /Condições fixas/ }))
    const condition = screen.getByRole('listitem', { name: 'Condição: Nome completo' })
    await user.clear(within(condition).getByLabelText('Valor de Nome completo'))
    await user.click(screen.getByRole('button', { name: 'Fechar filtros' }))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(screen.getByText('Complete o filtro “Nome completo contém…”.')).toBeInTheDocument()
  })
})

describe('Editor: pendências', () => {
  it('confere enquanto edita e aponta onde corrigir', async () => {
    const user = userEvent.setup()
    const message = 'O campo Nome completo (Colaboradores) está marcado para não ser usado nos relatórios.'
    renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)),
      'POST /reports/validate': () =>
        jsonResponse(200, {
          valid: false,
          errors: [
            { path: 'data.datasets[0].fields[1].ref.column', message },
            { path: 'data.datasets[0].filter.items[0].field.column', message },
          ],
          warnings: [],
        }),
    })
    const notice = await screen.findByText('Este relatório precisa de ajustes para rodar:')
    const box = notice.parentElement as HTMLElement
    // A mesma frase em dois lugares vira uma linha com os dois caminhos.
    expect(within(box).getAllByText(message, { exact: false })).toHaveLength(1)
    expect(await screen.findByRole('button', { name: 'Coluna Colaborador (com pendência)' })).toBeInTheDocument()

    await user.click(within(box).getByRole('button', { name: 'coluna “Colaborador”' }))
    expect(within(screen.getByRole('complementary', { name: 'Propriedades' })).getByRole('region', { name: 'Coluna' })).toBeInTheDocument()
    await user.click(within(box).getByRole('button', { name: 'filtros e perguntas' }))
    expect(screen.getByRole('dialog', { name: 'Filtros' })).toBeInTheDocument()
  })
})

describe('Editor: agrupar, totais e cálculos', () => {
  it('agrupa por um campo ligado, soma em reais e cria “anos de casa” pelo assistente', async () => {
    const user = userEvent.setup()
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => {
        const definition = existing()
        delete definition.data.datasets[0]!.filter
        delete definition.data.datasets[0]!.aggregates
        return jsonResponse(200, saved('r1', 'Ativos', definition, 3))
      },
      'POST /reports/r1/versions': (init) =>
        jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })
    const fields = await screen.findByRole('complementary', { name: 'Campos disponíveis' })
    await user.click(await within(fields).findByRole('button', { name: 'Incluir “Salário” na tabela' }))

    await user.click(screen.getByRole('button', { name: 'Tabela · uma linha por registro' }))
    const panel = screen.getByRole('complementary', { name: 'Propriedades' })
    await user.selectOptions(within(panel).getByRole('combobox', { name: 'Agrupar por' }), 'Outro campo…')
    const picker = screen.getByRole('dialog', { name: 'Agrupar por' })
    await user.click(within(picker).getByRole('button', { name: /Departamento/, expanded: false }))
    await user.click(await within(picker).findByRole('button', { name: 'Escolher “Nome do departamento”' }))
    expect(within(within(panel).getByRole('region', { name: 'Agrupar' })).getByRole('listitem')).toHaveTextContent(
      'Nome do departamento (Departamento)',
    )
    expect(screen.getByText('Nome do departamento (Departamento): exemplo')).toBeInTheDocument()

    // Ordenação fica no topo (não na tabela): 1º salário, depois matrícula.
    expect(within(panel).queryByRole('combobox', { name: 'Ordenar por' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Ordenação/ }))
    const sorting = screen.getByRole('dialog', { name: 'Ordenação' })
    await user.selectOptions(within(sorting).getByRole('combobox', { name: 'Ordenar por' }), 'Salário')
    await user.selectOptions(within(sorting).getByRole('combobox', { name: 'Ordem de Salário' }), 'Maior → menor')
    await user.selectOptions(within(sorting).getByRole('combobox', { name: 'Depois, por' }), 'Matrícula')
    expect(within(sorting).getAllByRole('listitem').map((item) => item.getAttribute('aria-label'))).toEqual([
      'Ordenação 1: Salário',
      'Ordenação 2: Matrícula',
    ])
    expect(within(sorting).getByText('Os grupos (em “Agrupar”, na tabela) vêm antes desta ordem.')).toBeInTheDocument()
    await user.click(within(sorting).getByRole('button', { name: 'Pronto' }))
    expect(screen.getByRole('button', { name: /^Ordenação\s*2$/ })).toBeInTheDocument()

    await user.click(within(panel).getByRole('button', { name: 'Total' }))
    const total = within(panel).getByRole('listitem', { name: 'Total: Quantidade' })
    await user.selectOptions(within(total).getByRole('combobox', { name: 'Tipo de total' }), 'sum')
    const sum = within(panel).getByRole('listitem', { name: 'Total: Total de Salário' })
    expect(within(sum).getByRole('combobox', { name: 'De qual campo' })).toHaveValue('salario') // decimal primeiro
    await user.selectOptions(within(sum).getByRole('combobox', { name: 'Formato do total' }), 'currency_brl')
    expect(screen.getByText('Subtotal do grupo: Total de Salário')).toBeInTheDocument()

    // Cálculo guiado: só datas aparecem para escolher.
    await user.click(within(fields).getByRole('button', { name: 'Novo cálculo' }))
    const calc = screen.getByRole('dialog', { name: 'Novo cálculo' })
    await user.click(within(calc).getByRole('button', { name: 'Escolher campo…' }))
    const dates = screen.getByRole('dialog', { name: 'Desde qual data' })
    expect(within(dates).queryByRole('button', { name: 'Escolher “Nome completo”' })).not.toBeInTheDocument()
    await user.click(within(dates).getByRole('button', { name: 'Escolher “Data de admissão”' }))
    expect(within(calc).getByLabelText('Nome do cálculo')).toHaveValue('Anos desde Data de admissão')
    await user.clear(within(calc).getByLabelText('Nome do cálculo'))
    await user.type(within(calc).getByLabelText('Nome do cálculo'), 'Anos de casa')
    // A conta aparece enquanto se monta.
    expect(within(calc).getByLabelText('Como fica a conta')).toHaveTextContent('Anos de casa = anos completos desde Data de admissão até hoje')
    await user.click(within(calc).getByRole('button', { name: 'Incluir na tabela' }))
    expect(tableHeaders()).toEqual(['Matrícula', 'Colaborador', 'Salário', 'Anos de casa'])
    // E nas propriedades da coluna calculada.
    await user.click(screen.getByRole('button', { name: /^Coluna Anos de casa/ }))
    expect(screen.getByLabelText('Conta do cálculo')).toHaveTextContent('Anos de casa = anos completos desde Data de admissão até hoje')
    // Clicando no cálculo na lista da esquerda: abre para ver e ajustar.
    await user.click(screen.getByRole('button', { name: 'Ver o cálculo “Anos de casa”' }))
    const editing = screen.getByRole('dialog', { name: 'Editar cálculo' })
    expect(within(editing).getByLabelText('Como fica a conta')).toHaveTextContent('Anos de casa = anos completos desde Data de admissão até hoje')
    await user.click(within(editing).getByRole('button', { name: 'Cancelar' }))

    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Versão 4 salva.')).toBeInTheDocument()
    const body = calls.find((c) => c.url === '/reports/r1/versions')?.body as { definition: Definition }
    const dataset = body.definition.data.datasets[0]!
    expect(dataset.group_by).toEqual(['departamento_nome_do_departamento'])
    expect(dataset.sort).toEqual([
      { key: 'salario', dir: 'desc' },
      { key: 'matricula', dir: 'asc' },
    ])
    expect(dataset.aggregates).toEqual([
      { key: 'quantidade', fn: 'sum', of: 'salario', scope: 'both', label: 'Total de Salário', format: 'currency_brl' },
    ])
    expect(dataset.calculated).toEqual([
      {
        key: 'anos_de_casa',
        label: 'Anos de casa',
        expr: { fn: 'years_between', args: [{ field: { table: 'root', column: 'admission_date' } }, { fn: 'today', args: [] }] },
      },
    ])
    const table = body.definition.layout.body[1]
    expect(table).toMatchObject({ totals: ['quantidade'], group_subtotals: ['quantidade'] })
  })
})

describe('Editor: fórmula livre', () => {
  it('cálculo de fora abre como fórmula, editável, com a conta em português; e salva', async () => {
    const user = userEvent.setup()
    const definition = existing()
    definition.data.datasets[0]!.calculated = [
      {
        key: 'cinco_anos',
        label: 'Cinco anos de casa',
        expr: { fn: 'add_years', args: [{ field: { table: 'root', column: 'admission_date' } }, { value: 5 }] },
      },
    ]
    const calls = renderEditor('/relatorios/r1/editar', {
      'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', definition, 3)),
      'POST /reports/r1/versions': (init) => jsonResponse(201, saved('r1', 'Ativos', JSON.parse(String(init?.body)).definition, 4)),
    })
    await user.click(await screen.findByRole('button', { name: 'Ver o cálculo “Cinco anos de casa”' }))
    const dialog = screen.getByRole('dialog', { name: 'Editar cálculo' })
    const box = within(dialog).getByLabelText('Fórmula')
    expect(box).toHaveValue('somar_anos([Data de admissão]; 5)')
    expect(within(dialog).getByLabelText('Como fica a conta')).toHaveTextContent('Cinco anos de casa = Data de admissão + 5 anos')

    // Qualquer conta: condição com campos do relatório (pelo nome que aparece) e do catálogo.
    await user.clear(box)
    await user.type(box, 'se([[Matrícula] > 100 e não vazio([[Data de admissão]); "Antigo"; "Novo"')
    expect(within(dialog).getByText(/A fórmula terminou antes da hora/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Salvar cálculo' })).toBeDisabled()
    await user.type(box, ')')
    expect(within(dialog).getByLabelText('Como fica a conta')).toHaveTextContent(
      'Cinco anos de casa = se (Matrícula > 100) e não (Data de admissão está vazio), então “Antigo”; senão “Novo”',
    )
    await user.click(within(dialog).getByRole('button', { name: 'Salvar cálculo' }))
    await user.click(screen.getByRole('button', { name: /Salvar/ }))
    await waitFor(() => expect(calls.some((c) => c.url === '/reports/r1/versions')).toBe(true))
    const body = calls.find((c) => c.url === '/reports/r1/versions')?.body as { definition: Definition }
    expect(body.definition.data.datasets[0]!.calculated?.[0]?.expr).toEqual({
      fn: 'if',
      args: [
        {
          fn: 'and',
          args: [
            { fn: 'gt', args: [{ field: { table: 'root', column: 'registration_number' } }, { value: 100 }] },
            { fn: 'not', args: [{ fn: 'is_empty', args: [{ field: { table: 'root', column: 'admission_date' } }] }] },
          ],
        },
        { value: 'Antigo' },
        { value: 'Novo' },
      ],
    })
  })

  it('avisa campo desconhecido e condição sozinha', async () => {
    const user = userEvent.setup()
    renderEditor('/relatorios/r1/editar', { 'GET /reports/r1': () => jsonResponse(200, saved('r1', 'Ativos', existing(), 3)) })
    await user.click(await screen.findByRole('button', { name: 'Novo cálculo' }))
    const dialog = screen.getByRole('dialog', { name: 'Novo cálculo' })
    await user.click(within(dialog).getByText('Fórmula livre (qualquer conta)'))
    const box = within(dialog).getByLabelText('Fórmula')
    await user.type(box, '[[Bônus] * 2')
    expect(within(dialog).getByText(/“Bônus” não é um campo do relatório/)).toBeInTheDocument()
    await user.clear(box)
    await user.type(box, '[[Matrícula] > 10')
    expect(within(dialog).getByText(/Uma condição sozinha não vira valor/)).toBeInTheDocument()
    // As funções entram no lugar do cursor.
    await user.clear(box)
    await user.click(within(dialog).getByRole('button', { name: 'se' }))
    expect(box).toHaveValue('se( ; ; )')
  })
})

describe('Editor no celular', () => {
  it('pede para usar um computador', () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: false,
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
    renderEditor('/relatorios/novo?categoria=c1')
    expect(screen.getByText('Para montar relatórios, use um computador.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Nome do relatório')).not.toBeInTheDocument()
  })

  it('no celular, abrir o editor de um relatório também pede um computador', () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: false,
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
    renderEditor('/relatorios/r1/editar')
    expect(screen.getByRole('heading', { name: 'Para montar relatórios, use um computador' })).toBeInTheDocument()
  })
})
