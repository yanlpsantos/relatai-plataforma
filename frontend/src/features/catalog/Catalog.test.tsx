import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import { CatalogPage } from './CatalogPage'
import { CatalogTablePage } from './CatalogTablePage'
import type { Catalog, Column, Discovery, Relationship, TableDetail, TableSummary } from './types'

const MANAGER = authenticatedAuth(['datasource:read', 'datasource:manage'])
const READER = authenticatedAuth(['datasource:read'])

const SOURCE = {
  id: 'ds1',
  name: 'RH Produção',
  kind: 'postgresql',
  kind_label: 'PostgreSQL',
  database: 'hr_demo',
  discovered_at: '2026-10-16T12:00:00Z',
}

function discovery(overrides: Partial<Discovery> = {}): Discovery {
  return {
    id: 'd1',
    created_at: new Date().toISOString(),
    status: 'ok',
    schemas: ['hr'],
    include_views: false,
    table_count: 2,
    view_count: 0,
    column_count: 21,
    duration_ms: 120,
    error_category: null,
    error_message: null,
    error_detail: null,
    changes: null,
    ...overrides,
  }
}

function table(overrides: Partial<TableSummary> = {}): TableSummary {
  return {
    id: 't1',
    schema_name: 'hr',
    name: 'employees',
    kind: 'table',
    comment: 'Colaboradores',
    label: 'Colaboradores',
    description: null,
    enabled: true,
    edited: false,
    column_count: 15,
    removed: false,
    ...overrides,
  }
}

const TABLES = [
  table({ id: 't2', name: 'departments', comment: 'Departamentos', label: 'Departamentos', column_count: 6 }),
  table(),
  table({ id: 't3', name: 'ferias_antigas', comment: 'Férias (legado)', label: 'Férias (legado)', removed: true }),
]

function renderCatalog(catalogs: Catalog[], { auth = MANAGER, routes = {}, source = SOURCE as Omit<typeof SOURCE, 'discovered_at'> & { discovered_at: string | null } } = {}) {
  let calls = 0
  let discoverBody: unknown = null
  const fetchMock = mockFetch((url, init) => {
    if (url.endsWith('/datasources/ds1')) return jsonResponse(200, source)
    if (url.endsWith('/datasources/ds1/catalog')) {
      const current = catalogs[Math.min(calls, catalogs.length - 1)]
      calls += 1
      return jsonResponse(200, current)
    }
    if (url.endsWith('/datasources/ds1/discover')) {
      discoverBody = JSON.parse(String(init?.body))
      return jsonResponse(200, discovery())
    }
    for (const [suffix, response] of Object.entries(routes)) {
      if (url.endsWith(suffix)) return (response as () => Response)()
    }
  })
  renderPage(<CatalogPage />, { path: '/fontes/:id/tabelas', url: '/fontes/ds1/tabelas', auth })
  return { fetchMock, body: () => discoverBody }
}

describe('CatalogPage', () => {
  it('guia a primeira descoberta e mostra as tabelas encontradas', async () => {
    const view = renderCatalog(
      [
        { last_discovery: null, tables: [] },
        { last_discovery: discovery(), tables: TABLES.slice(0, 2) },
      ],
      { routes: { '/schemas': () => jsonResponse(200, [{ name: 'hr', tables: 4, views: 0 }]) } },
    )

    expect(await screen.findByRole('heading', { name: 'Tabelas de RH Produção' })).toBeInTheDocument()
    expect(await screen.findByText(/Vamos ler a área/)).toHaveTextContent('Vamos ler a área hr (4 tabelas).')
    expect(screen.getByText(/Nenhum dado dos registros sai do banco/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/Incluir visões/)).not.toBeInTheDocument()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Descobrir tabelas' }))

    expect(await screen.findByRole('link', { name: /employees/ })).toHaveAttribute('href', '/fontes/ds1/tabelas/t1')
    expect(view.body()).toEqual({ schemas: ['hr'], include_views: false })
    // O sucesso não vira aviso na tela.
    expect(screen.queryByText(/Estrutura lida/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Descobrir tabelas' })).not.toBeInTheDocument()
  })

  it('deixa escolher áreas e visões, lembrando a descoberta anterior', async () => {
    const view = renderCatalog([{ last_discovery: discovery({ schemas: ['rh'] }), tables: TABLES.slice(0, 2) }], {
      routes: {
        '/schemas': () =>
          jsonResponse(200, [
            { name: 'financeiro', tables: 9990, views: 0 },
            { name: 'rh', tables: 40, views: 3 },
          ]),
      },
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Descobrir de novo/ }))

    const financeiro = await screen.findByRole('checkbox', { name: /financeiro/ })
    expect(financeiro).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: /^rh/ })).toBeChecked()

    // Passar do limite de 10.000 bloqueia e explica.
    await user.click(financeiro)
    expect(screen.getByRole('alert')).toHaveTextContent('10.030 tabelas')
    expect(screen.getByRole('button', { name: 'Descobrir tabelas' })).toBeDisabled()

    await user.click(financeiro)
    await user.click(screen.getByRole('checkbox', { name: /Incluir visões/ }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Descobrir tabelas' }))
    await screen.findByRole('button', { name: /Descobrir de novo/ }) // painel fecha ao terminar
    expect(view.body()).toEqual({ schemas: ['rh'], include_views: true })
  })

  it('pede nova descoberta quando a conexão passou a apontar para outro banco', async () => {
    renderCatalog([{ last_discovery: discovery(), tables: TABLES.slice(0, 2) }], {
      source: { ...SOURCE, database: 'rh_novo', discovered_at: null },
      routes: { '/schemas': () => jsonResponse(200, [{ name: 'dbo', tables: 3901, views: 0 }]) },
    })
    expect(await screen.findByText(/mudou \(rh_novo\) depois da última descoberta/)).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Descobrir tabelas' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Descobrir de novo/ })).not.toBeInTheDocument()
  })

  it('explica quando não consegue ler o banco', async () => {
    renderCatalog([{ last_discovery: null, tables: [] }], {
      routes: {
        '/schemas': () =>
          jsonResponse(422, {
            error: {
              code: 'source_unavailable',
              message: 'Usuário ou senha incorretos.',
              request_id: 'r1',
              details: { category: 'auth_failed', detail: 'FATAL: password authentication failed' },
            },
          }),
      },
    })
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Usuário ou senha incorretos.')
    expect(within(alert).getByText('FATAL: password authentication failed')).toBeInTheDocument()
  })

  it('marca o que não existe mais, sem lista do que mudou na descoberta', async () => {
    renderCatalog([
      {
        last_discovery: discovery({
          changes: {
            added_tables: ['hr.ferias'],
            removed_tables: [],
            added_columns: ['hr.employees.email', 'hr.employees.phone'],
            removed_columns: [],
            changed_columns: [{ column: 'hr.employees.salary', before: 'INTEGER', after: 'NUMERIC(12, 2)' }],
            truncated: false,
          },
        }),
        tables: TABLES,
      },
    ])
    expect(await screen.findByText('Não existe mais no banco')).toBeInTheDocument()
    expect(screen.queryByText('1 tabela nova')).not.toBeInTheDocument()
  })

  it('mostra a falha da última descoberta sem esconder o catálogo anterior', async () => {
    renderCatalog([
      {
        last_discovery: discovery({
          status: 'error',
          error_category: 'timeout',
          error_message: 'O servidor não respondeu a tempo.',
          error_detail: 'timed out',
        }),
        tables: TABLES.slice(0, 2),
      },
    ])
    expect(await screen.findByRole('alert')).toHaveTextContent('O servidor não respondeu a tempo.')
    expect(screen.getByRole('link', { name: /departments/ })).toBeInTheDocument()
  })

  it('busca sem ligar para acentos e maiúsculas', async () => {
    renderCatalog([{ last_discovery: discovery(), tables: TABLES }])
    const user = userEvent.setup()
    await user.type(await screen.findByRole('searchbox', { name: 'Buscar tabela' }), 'FERIAS')
    expect(screen.getByRole('link', { name: /ferias_antigas/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /employees/ })).not.toBeInTheDocument()

    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'xyz')
    expect(screen.getByText('Nenhuma tabela encontrada para “xyz”.')).toBeInTheDocument()
  })

  it('mostra o nome amigável e esconde tabelas sem tirá-las da tela na hora', async () => {
    const hiddenBefore = table({ id: 't4', name: 'logs', label: null, comment: null, enabled: false })
    const tables = [...TABLES.slice(0, 2), hiddenBefore]
    renderCatalog(
      [
        { last_discovery: discovery(), tables },
        { last_discovery: discovery(), tables: [tables[0]!, { ...tables[1]!, enabled: false }, hiddenBefore] },
      ],
      {
        routes: {
          '/catalog/tables/t1': () => jsonResponse(200, { ...tables[1], enabled: false }),
        },
      },
    )
    const fetchMock = vi.mocked(fetch)
    const user = userEvent.setup()

    const employees = await screen.findByRole('link', { name: /Colaboradores/ })
    expect(employees).toHaveTextContent('employees')
    // Já estava escondida ao abrir: só aparece pedindo.
    expect(screen.queryByRole('link', { name: /logs/ })).not.toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'Mostrar escondidas (1)' }))
    expect(screen.getByRole('link', { name: /logs/ })).toHaveTextContent('Escondida')
    await user.click(screen.getByRole('checkbox', { name: 'Mostrar escondidas (1)' }))

    await user.click(screen.getByRole('switch', { name: 'Usar “Colaboradores” nos relatórios' }))
    const call = fetchMock.mock.calls.find(([url, init]) => String(url).endsWith('/t1') && init?.method === 'PATCH')
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ enabled: false })
    // Continua na lista (marcada), para a pessoa ver o que fez e poder desfazer.
    expect(await screen.findByText('Escondida')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Usar “Colaboradores” nos relatórios' })).not.toBeChecked()

    await user.type(screen.getByRole('searchbox'), 'departamentos')
    expect(screen.getByRole('link', { name: /Departamentos/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Colaboradores/ })).not.toBeInTheDocument()
  })

  it('quem só visualiza vê as tabelas, mas não descobre', async () => {
    renderCatalog([{ last_discovery: null, tables: [] }], { auth: READER })
    expect(await screen.findByText(/ainda não foram descobertas/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Descobrir/ })).not.toBeInTheDocument()
  })

  it('quem só visualiza não liga nem desliga tabelas', async () => {
    renderCatalog([{ last_discovery: discovery(), tables: TABLES }], { auth: READER })
    expect(await screen.findByRole('link', { name: /Colaboradores/ })).toBeInTheDocument()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })
})

describe('CatalogTablePage', () => {
  function column(overrides: Partial<Column> & Pick<Column, 'id' | 'name'>): Column {
    return {
      position: 1,
      data_type: 'INTEGER',
      logical_type: 'integer',
      nullable: false,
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

  function relationship(overrides: Partial<Relationship> = {}): Relationship {
    return {
      id: 'r1',
      origin: 'declared',
      name: 'Departamentos',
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
      ...overrides,
    }
  }

  const DETAIL: TableDetail = {
    ...table(),
    columns: [
      column({ id: 'c1', name: 'id', primary_key: true }),
      column({
        id: 'c2',
        name: 'salary',
        position: 2,
        data_type: 'NUMERIC(12, 2)',
        logical_type: 'decimal',
        comment: 'Salário mensal',
        label: 'Salário mensal',
      }),
      column({
        id: 'c3',
        name: 'status',
        position: 3,
        data_type: 'VARCHAR(12)',
        logical_type: 'text',
        description: 'Situação: ACTIVE (ativo), ON_LEAVE (afastado)',
      }),
      column({ id: 'c4', name: 'cpf', position: 4, logical_type: 'text', label: 'CPF', enabled: false }),
      column({ id: 'c5', name: 'antiga', position: 5, logical_type: 'text', nullable: true, removed: true }),
    ],
    references: [relationship()],
    referenced_by: [],
    external_references: [{ columns: ['cost_center'], other_schema: 'fin', other_table: 'centros', other_columns: ['id'] }],
  }

  it('mostra campos em linguagem simples e as ligações', async () => {
    mockFetch((url) => (url.endsWith('/catalog/tables/t1') ? jsonResponse(200, DETAIL) : undefined))
    renderPage(<CatalogTablePage />, { path: '/fontes/:id/tabelas/:tableId', url: '/fontes/ds1/tabelas/t1', auth: READER })

    expect(await screen.findByRole('heading', { name: 'Colaboradores' })).toBeInTheDocument()
    expect(screen.getByText(/área hr · 4 campos/)).toHaveTextContent('employees · área hr · 4 campos')
    const salary = screen.getByRole('row', { name: /Salário mensal/ })
    expect(salary).toHaveTextContent('Número decimal')
    expect(salary).toHaveTextContent('salary') // o nome técnico aparece menor
    expect(screen.getByRole('row', { name: /^id/ })).toHaveTextContent('Chave')
    expect(screen.getByRole('row', { name: /^status/ })).toHaveTextContent('Situação: ACTIVE')
    expect(screen.getByRole('row', { name: /CPF/ })).toHaveTextContent('Escondido')
    expect(screen.getByRole('row', { name: /antiga/ })).toHaveTextContent('Não existe mais no banco')
    // Quem só visualiza não edita.
    expect(screen.queryByRole('button', { name: /Editar/ })).not.toBeInTheDocument()

    expect(screen.getByRole('link', { name: 'Departamentos' })).toHaveAttribute('href', '/fontes/ds1/tabelas/t2')
    expect(screen.getByText('fin.centros')).toBeInTheDocument() // fora do catálogo: sem link
    expect(screen.queryByText('Tabelas que apontam para esta')).not.toBeInTheDocument()
  })

  it('explica quando o banco não declara ligações', async () => {
    mockFetch((url) =>
      url.endsWith('/catalog/tables/t1')
        ? jsonResponse(200, { ...DETAIL, references: [], external_references: [] })
        : undefined,
    )
    renderPage(<CatalogTablePage />, { path: '/fontes/:id/tabelas/:tableId', url: '/fontes/ds1/tabelas/t1', auth: READER })
    expect(await screen.findByText(/não declara nenhuma ligação/)).toBeInTheDocument()
  })

  it('avisa quando a tabela não existe', async () => {
    mockFetch((url) =>
      url.endsWith('/catalog/tables/t9') ? errorResponse(404, 'not_found', 'Tabela não encontrada no catálogo.') : undefined,
    )
    renderPage(<CatalogTablePage />, { path: '/fontes/:id/tabelas/:tableId', url: '/fontes/ds1/tabelas/t9', auth: READER })
    expect(await screen.findByRole('alert')).toHaveTextContent('Tabela não encontrada no catálogo.')
  })

  function renderEditor(onPatch: (body: unknown) => Response) {
    const bodies: unknown[] = []
    mockFetch((url, init) => {
      if (!url.endsWith('/catalog/tables/t1')) return undefined
      if (init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body))
        bodies.push(body)
        return onPatch(body)
      }
      return jsonResponse(200, DETAIL)
    })
    renderPage(<CatalogTablePage />, { path: '/fontes/:id/tabelas/:tableId', url: '/fontes/ds1/tabelas/t1', auth: MANAGER })
    return bodies
  }

  it('edita nomes, descrições e o que usar, enviando só o que mudou', async () => {
    const saved: TableDetail = {
      ...DETAIL,
      label: 'Pessoas',
      edited: true,
      columns: DETAIL.columns.map((c) => (c.id === 'c1' ? { ...c, label: 'Código', edited: true } : c)),
    }
    const bodies = renderEditor(() => jsonResponse(200, saved))
    const user = userEvent.setup()

    await user.click(await screen.findByRole('button', { name: 'Editar nomes e campos' }))
    expect(screen.getByRole('heading', { name: 'Editar Colaboradores' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salvar alterações' })).toBeDisabled()
    // Campo que não existe mais no banco não aparece para editar.
    expect(screen.queryByRole('textbox', { name: 'Nome amigável de antiga' })).not.toBeInTheDocument()

    const tableName = screen.getByRole('textbox', { name: 'Nome amigável' })
    await user.clear(tableName)
    await user.type(tableName, '  Pessoas ')
    await user.type(screen.getByRole('textbox', { name: 'Nome amigável de id' }), 'Código')
    await user.clear(screen.getByRole('textbox', { name: 'Descrição de status' }))
    await user.click(screen.getByRole('switch', { name: 'Usar cpf nos relatórios' }))
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(await screen.findByText('Alterações salvas.')).toBeInTheDocument()
    expect(bodies).toEqual([
      {
        label: 'Pessoas',
        columns: [
          { id: 'c1', label: 'Código' },
          { id: 'c3', description: null },
          { id: 'c4', enabled: true },
        ],
      },
    ])
    expect(screen.getByRole('heading', { name: 'Pessoas' })).toBeInTheDocument()
    expect(screen.getByRole('row', { name: /Código/ })).toHaveTextContent('id')
  })

  it('aponta o nome repetido que o servidor recusou', async () => {
    renderEditor(() =>
      jsonResponse(422, {
        error: {
          code: 'duplicate_label',
          message: 'Já existe outro campo com o nome “Salário mensal”. Escolha outro.',
          request_id: 'r1',
          details: { ids: ['c1', 'c2'] },
        },
      }),
    )
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Editar nomes e campos' }))
    const idName = screen.getByRole('textbox', { name: 'Nome amigável de id' })
    await user.type(idName, 'salario mensal')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Já existe outro campo com o nome “Salário mensal”.')
    expect(idName).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('textbox', { name: 'Nome amigável de salary' })).toHaveAttribute('aria-invalid', 'true')
  })

  it('pergunta antes de descartar alterações', async () => {
    renderEditor(() => jsonResponse(200, DETAIL))
    const confirm = vi.spyOn(window, 'confirm')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Editar nomes e campos' }))

    // Sem alterações, cancela direto.
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(confirm).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Editar nomes e campos' }))
    await user.type(screen.getByRole('textbox', { name: 'Nome amigável de id' }), 'Código')
    confirm.mockReturnValueOnce(false)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.getByRole('heading', { name: 'Editar Colaboradores' })).toBeInTheDocument()

    // Sair por um link também pergunta.
    confirm.mockReturnValueOnce(false)
    await user.click(screen.getByRole('link', { name: /Todas as tabelas/ }))
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('heading', { name: 'Editar Colaboradores' })).toBeInTheDocument()

    confirm.mockReturnValueOnce(true)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.getByRole('heading', { name: 'Colaboradores' })).toBeInTheDocument()
    confirm.mockRestore()
  })

  describe('ligações', () => {
    const DEPARTMENTS: TableDetail = {
      ...table({ id: 't2', name: 'departments', label: 'Departamentos' }),
      columns: [
        column({ id: 'd1', name: 'id', primary_key: true }),
        column({ id: 'd2', name: 'company_id', position: 2 }),
      ],
      references: [],
      referenced_by: [],
      external_references: [],
    }

    function renderLinks(detail: TableDetail, auth = MANAGER) {
      const requests: { method: string; url: string; body: unknown }[] = []
      mockFetch((url, init) => {
        const method = init?.method ?? 'GET'
        if (method !== 'GET') {
          requests.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
          if (method === 'DELETE') return new Response(null, { status: 204 })
          return jsonResponse(method === 'POST' ? 201 : 200, relationship())
        }
        if (url.endsWith('/catalog/tables/t1')) return jsonResponse(200, detail)
        if (url.endsWith('/catalog/tables/t2')) return jsonResponse(200, DEPARTMENTS)
        if (url.endsWith('/datasources/ds1/catalog')) return jsonResponse(200, { last_discovery: discovery(), tables: TABLES })
      })
      renderPage(<CatalogTablePage />, { path: '/fontes/:id/tabelas/:tableId', url: '/fontes/ds1/tabelas/t1', auth })
      return requests
    }

    it('liga, desliga, renomeia e só exclui as criadas no RelatAI', async () => {
      const manual = relationship({
        id: 'r2',
        origin: 'manual',
        name: 'Empregador',
        custom_name: 'Empregador',
        broken: true,
        to_table: 'Empresas do grupo',
        pairs: [{ from_column: { name: 'antiga', label: null }, to_column: { name: 'id', label: null } }],
      })
      const requests = renderLinks({ ...DETAIL, references: [relationship(), manual] })
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
      const user = userEvent.setup()

      const declared = await screen.findByRole('switch', { name: 'Usar a ligação “Departamentos” nos relatórios' })
      expect(screen.getByText('Do banco')).toBeInTheDocument()
      expect(screen.getByText('Quebrada')).toBeInTheDocument()
      expect(screen.getByText(/Ela não será usada até ser recriada/)).toBeInTheDocument()
      // Só a manual pode ser excluída.
      expect(screen.getAllByRole('button', { name: /Excluir/ })).toHaveLength(1)

      await user.click(declared)
      await user.click(screen.getAllByRole('button', { name: /Renomear/ })[0]!)
      await user.type(screen.getByRole('textbox', { name: 'Novo nome da ligação “Departamentos”' }), 'Lotação')
      await user.click(screen.getByRole('button', { name: 'Salvar' }))
      await user.click(screen.getByRole('button', { name: /Excluir/ }))

      await vi.waitFor(() => expect(requests).toHaveLength(3))
      expect(requests).toEqual([
        { method: 'PATCH', url: expect.stringMatching(/relationships\/r1$/), body: { enabled: false } },
        { method: 'PATCH', url: expect.stringMatching(/relationships\/r1$/), body: { name: 'Lotação' } },
        { method: 'DELETE', url: expect.stringMatching(/relationships\/r2$/), body: null },
      ])
      expect(confirm).toHaveBeenCalledWith('Excluir a ligação “Empregador”?')
      confirm.mockRestore()
    })

    it('cria uma ligação guiada, avisando sobre tipos diferentes', async () => {
      const requests = renderLinks({ ...DETAIL, references: [] })
      const user = userEvent.setup()

      await user.click(await screen.findByRole('button', { name: 'Criar ligação' }))
      await user.selectOptions(await screen.findByRole('combobox', { name: 'Colaboradores aponta para' }), 't2')

      // A chave de Departamentos já vem sugerida.
      const firstTo = await screen.findByRole('combobox', { name: 'Campo em Departamentos' })
      expect(firstTo).toHaveValue('id')
      expect(screen.getByRole('button', { name: 'Criar ligação' })).toBeDisabled()

      await user.selectOptions(screen.getByRole('combobox', { name: 'Campo em Colaboradores' }), 'status')
      expect(screen.getByText(/status é Texto e id é Número inteiro/)).toBeInTheDocument()
      await user.selectOptions(screen.getByRole('combobox', { name: 'Campo em Colaboradores' }), 'salary')
      // Nome automático: o nome amigável do campo (ou, sem ele, o da tabela de destino).
      expect(screen.getByPlaceholderText('Salário mensal')).toBeInTheDocument()
      expect(screen.getByText(/o RelatAI vai buscar o registro de/)).toHaveTextContent('salary = id')

      await user.click(screen.getByRole('button', { name: /Usar mais um campo/ }))
      const froms = screen.getAllByRole('combobox', { name: 'Campo em Colaboradores' })
      const tos = screen.getAllByRole('combobox', { name: 'Campo em Departamentos' })
      await user.selectOptions(froms[1]!, 'id')
      await user.selectOptions(tos[1]!, 'company_id')
      await user.type(screen.getByRole('textbox', { name: 'Nome da ligação (opcional)' }), 'Teste')
      await user.click(screen.getByRole('button', { name: 'Criar ligação' }))

      await vi.waitFor(() => expect(requests).toHaveLength(1))
      expect(requests[0]).toEqual({
        method: 'POST',
        url: expect.stringMatching(/catalog\/relationships$/),
        body: {
          from_table_id: 't1',
          to_table_id: 't2',
          pairs: [
            { from_column: 'salary', to_column: 'id' },
            { from_column: 'id', to_column: 'company_id' },
          ],
          name: 'Teste',
        },
      })
      await vi.waitFor(() => expect(screen.queryByText('Nova ligação')).not.toBeInTheDocument())
    })

    it('mostra o nome automático que o servidor vai dar', async () => {
      renderLinks({ ...DETAIL, references: [relationship()] })
      const user = userEvent.setup()
      await user.click(await screen.findByRole('button', { name: 'Criar ligação' }))
      await user.selectOptions(await screen.findByRole('combobox', { name: 'Colaboradores aponta para' }), 't2')
      await user.selectOptions(await screen.findByRole('combobox', { name: 'Campo em Colaboradores' }), 'id')
      // Já existe "Departamentos" (automático): a nova ganha os campos entre parênteses.
      expect(screen.getByText('Em branco, fica “Departamentos (id)”.')).toBeInTheDocument()
    })

    it('pede outro nome quando o automático repete um nome dado por alguém', async () => {
      renderLinks({ ...DETAIL, references: [relationship({ custom_name: 'Departamentos' })] })
      const user = userEvent.setup()
      await user.click(await screen.findByRole('button', { name: 'Criar ligação' }))
      await user.selectOptions(await screen.findByRole('combobox', { name: 'Colaboradores aponta para' }), 't2')
      await user.selectOptions(await screen.findByRole('combobox', { name: 'Campo em Colaboradores' }), 'id')
      expect(screen.getByText('Já existe uma ligação chamada “Departamentos”. Dê outro nome.')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Criar ligação' })).toBeDisabled()
      await user.type(screen.getByRole('textbox', { name: 'Nome da ligação (opcional)' }), 'Outro')
      expect(screen.getByRole('button', { name: 'Criar ligação' })).toBeEnabled()
    })

    it('quem só visualiza vê as ligações, sem botões', async () => {
      renderLinks(DETAIL, READER)
      expect(await screen.findByRole('link', { name: 'Departamentos' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /Criar ligação|Renomear|Excluir/ })).not.toBeInTheDocument()
      expect(screen.queryByRole('switch')).not.toBeInTheDocument()
    })
  })
})
