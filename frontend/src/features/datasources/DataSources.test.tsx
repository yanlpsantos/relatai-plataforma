import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import { DataSourceFormPage } from './DataSourceFormPage'
import { DataSourcesPage } from './DataSourcesPage'
import type { DataSource } from './types'

const MANAGER = authenticatedAuth(['datasource:read', 'datasource:manage'])
const READER = authenticatedAuth(['datasource:read'])

const KINDS = [
  { kind: 'postgresql', label: 'PostgreSQL', default_port: 5432, ssl_modes: ['prefer', 'require', 'disable'] },
  { kind: 'sqlserver', label: 'SQL Server', default_port: 1433, ssl_modes: ['prefer', 'require', 'disable'] },
  { kind: 'oracle', label: 'Oracle', default_port: 1521, ssl_modes: ['disable', 'require'] },
]

function source(overrides: Partial<DataSource> = {}): DataSource {
  return {
    id: 'ds1',
    name: 'RH Produção',
    kind: 'postgresql',
    kind_label: 'PostgreSQL',
    host: 'banco.empresa.com',
    port: 5432,
    database: 'rh',
    username: 'leitor',
    options: { ssl_mode: 'prefer' },
    has_password: true,
    status: 'ok',
    last_tested_at: new Date().toISOString(),
    last_test_message: null,
    last_test_category: null,
    server_version: 'PostgreSQL 17.2',
    read_only: true,
    discovered_at: null,
    discovered_table_count: null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    ...overrides,
  }
}

const OK_TEST = {
  ok: true,
  message: 'Conexão bem-sucedida.',
  category: null,
  detail: null,
  latency_ms: 12,
  server_version: 'PostgreSQL 17.2',
  read_only: false,
}

describe('DataSourcesPage', () => {
  it('orienta quem ainda não conectou nenhum banco', async () => {
    mockFetch((url) => (url.endsWith('/datasources') ? jsonResponse(200, []) : undefined))
    renderPage(<DataSourcesPage />, { path: '/fontes', auth: MANAGER })

    expect(await screen.findByRole('heading', { name: 'Nenhum banco de dados conectado' })).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Conectar banco de dados' }))
    expect(screen.getByTestId('location')).toHaveTextContent('/fontes/nova')
  })

  it('não oferece ações de gestão para quem só pode ver', async () => {
    mockFetch((url) => (url.endsWith('/datasources') ? jsonResponse(200, [source()]) : undefined))
    renderPage(<DataSourcesPage />, { path: '/fontes', auth: READER })

    expect(await screen.findByText('RH Produção')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Testar conexão/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Editar/ })).not.toBeInTheDocument()
  })

  it('mostra estado, falha e testa de novo', async () => {
    let tested = ''
    mockFetch((url) => {
      if (url.endsWith('/datasources'))
        return jsonResponse(200, [
          source(),
          source({
            id: 'ds2',
            name: 'Financeiro',
            status: 'error',
            last_test_message: 'Usuário ou senha incorretos.',
          }),
        ])
      if (url.endsWith('/datasources/ds2/test')) {
        tested = 'ds2'
        return jsonResponse(200, { ...source({ id: 'ds2', name: 'Financeiro' }), test: OK_TEST })
      }
    })
    renderPage(<DataSourcesPage />, { path: '/fontes', auth: MANAGER })

    const failing = await screen.findByRole('region', { name: 'Financeiro' })
    expect(within(failing).getByText('Falha na conexão')).toBeInTheDocument()
    expect(within(failing).getByRole('alert')).toHaveTextContent('Usuário ou senha incorretos.')
    expect(screen.getByText('Usuário somente leitura — ótimo.')).toBeInTheDocument()

    await userEvent.setup().click(within(failing).getByRole('button', { name: /Testar conexão/ }))
    expect(tested).toBe('ds2')
  })
})

describe('DataSourceFormPage', () => {
  async function fill(values: Record<string, string>) {
    const user = userEvent.setup()
    for (const [label, value] of Object.entries(values)) {
      const input = screen.getByLabelText(label)
      await user.clear(input)
      if (value) await user.type(input, value)
    }
    return user
  }

  it('valida antes de testar e mostra o resultado do teste', async () => {
    let body: Record<string, unknown> = {}
    mockFetch((url, init) => {
      if (url.endsWith('/datasources/kinds')) return jsonResponse(200, KINDS)
      if (url.endsWith('/datasources/test')) {
        body = JSON.parse(String(init?.body))
        return jsonResponse(200, OK_TEST)
      }
    })
    renderPage(<DataSourceFormPage />, { path: '/fontes/nova', auth: MANAGER })
    await screen.findByRole('heading', { name: 'Conectar banco de dados' })
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /Testar conexão/ }))
    expect(screen.getByText('Informe o endereço do servidor.')).toBeInTheDocument()

    await fill({
      'Endereço do servidor': 'banco.empresa.com',
      'Nome do banco de dados': 'rh',
      Usuário: 'leitor',
      Senha: 'segredo',
    })
    await user.click(screen.getByRole('button', { name: /Testar conexão/ }))

    expect(await screen.findByText('Conexão funcionando!')).toBeInTheDocument()
    expect(screen.getByText(/consegue alterar dados/)).toBeInTheDocument()
    expect(body).toMatchObject({ kind: 'postgresql', host: 'banco.empresa.com', port: 5432, password: 'segredo' })
  })

  it('adapta o formulário a cada banco (Oracle: serviço ou SID, SSL próprio)', async () => {
    let body: Record<string, unknown> = {}
    mockFetch((url, init) => {
      if (url.endsWith('/datasources/kinds')) return jsonResponse(200, KINDS)
      if (url.endsWith('/datasources/test')) {
        body = JSON.parse(String(init?.body))
        return jsonResponse(200, OK_TEST)
      }
    })
    renderPage(<DataSourceFormPage />, { path: '/fontes/nova', auth: MANAGER })
    await screen.findByRole('heading', { name: 'Conectar banco de dados' })
    const user = userEvent.setup()
    const ssl = () => screen.getByLabelText('Conexão segura (SSL)')

    await user.click(screen.getByRole('radio', { name: /Oracle/ }))
    expect(screen.getByLabelText('Porta')).toHaveValue('1521')
    expect(ssl()).toHaveValue('disable')
    expect(within(ssl()).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Desativada (padrão)',
      'Obrigatória (TCPS)',
    ])
    expect(screen.getByText(/o nome do serviço \(service name\) ou o SID/)).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Identificar o banco pelo'), 'sid')
    await fill({ 'Endereço do servidor': 'oracle.empresa.com', SID: 'ORCL', Usuário: 'leitor', Senha: 'segredo' })
    await user.click(screen.getByRole('button', { name: /Testar conexão/ }))
    await screen.findByText('Conexão funcionando!')
    expect(body).toMatchObject({
      kind: 'oracle',
      port: 1521,
      database: 'ORCL',
      options: { ssl_mode: 'disable', oracle_identifier: 'sid' },
    })

    // De volta a um banco sem essas opções: porta e SSL voltam ao padrão dele.
    await user.click(screen.getByRole('radio', { name: /PostgreSQL/ }))
    expect(screen.getByLabelText('Porta')).toHaveValue('5432')
    expect(ssl()).toHaveValue('prefer')
    expect(screen.queryByLabelText('Identificar o banco pelo')).not.toBeInTheDocument()
    await fill({ 'Nome do banco de dados': 'rh' })
    await user.click(screen.getByRole('button', { name: /Testar conexão/ }))
    await screen.findByText('Conexão funcionando!')
    expect(body.options).toEqual({ ssl_mode: 'prefer' })
  })

  it('explica a instância nomeada do SQL Server', async () => {
    mockFetch((url) => (url.endsWith('/datasources/kinds') ? jsonResponse(200, KINDS) : undefined))
    renderPage(<DataSourceFormPage />, { path: '/fontes/nova', auth: MANAGER })
    await screen.findByRole('heading', { name: 'Conectar banco de dados' })

    await userEvent.setup().click(screen.getByRole('radio', { name: /SQL Server/ }))
    expect(screen.getByLabelText('Porta')).toHaveValue('1433')
    expect(screen.getByText(/Instância nomeada/)).toBeInTheDocument()
  })

  it('salva e volta para a lista com aviso', async () => {
    mockFetch((url) => {
      if (url.endsWith('/datasources/kinds')) return jsonResponse(200, KINDS)
      if (url.endsWith('/datasources')) return jsonResponse(201, { ...source(), test: OK_TEST })
    })
    renderPage(<DataSourceFormPage />, { path: '/fontes/nova', auth: MANAGER })
    await screen.findByRole('heading', { name: 'Conectar banco de dados' })

    const user = await fill({
      Nome: 'RH Produção',
      'Endereço do servidor': 'banco.empresa.com',
      'Nome do banco de dados': 'rh',
      Usuário: 'leitor',
      Senha: 'segredo',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar conexão' }))

    expect(await screen.findByTestId('location')).toHaveTextContent('/fontes')
    expect(screen.getByTestId('location')).toHaveTextContent('salva e funcionando')
  })

  it('mostra no campo quando o nome já existe', async () => {
    mockFetch((url) => {
      if (url.endsWith('/datasources/kinds')) return jsonResponse(200, KINDS)
      if (url.endsWith('/datasources')) return errorResponse(409, 'name_taken', 'Já existe uma conexão com este nome.')
    })
    renderPage(<DataSourceFormPage />, { path: '/fontes/nova', auth: MANAGER })
    await screen.findByRole('heading', { name: 'Conectar banco de dados' })
    const user = await fill({
      Nome: 'RH Produção',
      'Endereço do servidor': 'banco.empresa.com',
      'Nome do banco de dados': 'rh',
      Usuário: 'leitor',
      Senha: 'segredo',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar conexão' }))

    expect(await screen.findByText('Já existe uma conexão com este nome.')).toBeInTheDocument()
    expect(screen.getByLabelText('Nome')).toHaveAttribute('aria-invalid', 'true')
  })

  it('edita sem exigir a senha de novo', async () => {
    let putBody: Record<string, unknown> = {}
    let testBody: Record<string, unknown> = {}
    mockFetch((url, init) => {
      if (url.endsWith('/datasources/kinds')) return jsonResponse(200, KINDS)
      if (url.endsWith('/datasources/test')) {
        testBody = JSON.parse(String(init?.body))
        return jsonResponse(200, OK_TEST)
      }
      if (url.endsWith('/datasources/ds1') && init?.method === 'PUT') {
        putBody = JSON.parse(String(init.body))
        return jsonResponse(200, { ...source({ name: 'RH (novo nome)' }), test: null })
      }
      if (url.endsWith('/datasources/ds1')) return jsonResponse(200, source())
    })
    renderPage(<DataSourceFormPage />, { path: '/fontes/:id', url: '/fontes/ds1', auth: MANAGER })

    expect(await screen.findByRole('heading', { name: 'Editar conexão' })).toBeInTheDocument()
    expect(screen.getByLabelText('Endereço do servidor')).toHaveValue('banco.empresa.com')
    const user = await fill({ Nome: 'RH (novo nome)' })

    await user.click(screen.getByRole('button', { name: /Testar conexão/ }))
    await screen.findByText('Conexão funcionando!')
    expect(testBody).toMatchObject({ data_source_id: 'ds1' })
    expect(testBody).not.toHaveProperty('password')

    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))
    expect(await screen.findByTestId('location')).toHaveTextContent('Alterações salvas')
    expect(putBody).toMatchObject({ name: 'RH (novo nome)' })
    expect(putBody).not.toHaveProperty('password')
  })
})
