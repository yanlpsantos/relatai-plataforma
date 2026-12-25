import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import { ReportsPage } from './ReportsPage'
import { RunReportPage } from './RunReportPage'
import type { Question, RenderedReport, ReportDetail, ReportSummary } from './types'

const ADMIN = authenticatedAuth(['report:run', 'report:edit', 'report:delete', 'query:debug'])
const VIEWER = authenticatedAuth(['report:run'])

function summary(overrides: Partial<ReportSummary> = {}): ReportSummary {
  return {
    id: 'r1',
    code: 1,
    name: 'Colaboradores ativos',
    description: 'Por departamento',
    category: null,
    current_version: 3,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    updated_by: { id: 'u1', name: 'Ana Souza' },
    needs_attention: false,
    data_sources: [{ id: 'ds1', name: 'RH Demo' }],
    archived_at: null,
    ...overrides,
  }
}

function detail(overrides: Partial<ReportDetail> = {}): ReportDetail {
  return {
    ...summary(),
    version: {
      number: 3,
      source: 'user',
      restored_from: null,
      note: null,
      problem_count: 0,
      created_at: new Date().toISOString(),
      created_by: null,
    },
    definition: {},
    errors: [],
    warnings: [],
    ...overrides,
  }
}

const ADMITTED: Question = {
  key: 'admitidos_desde',
  label: 'Admitidos a partir de',
  type: 'date',
  required: false,
  multiple: false,
  options: null,
  default: null,
}

function rendered(overrides: Partial<RenderedReport> = {}): RenderedReport {
  const cell = (text: string, value: unknown = text) => ({ text, value })
  return {
    schema_version: 1,
    generated_at: '2026-09-29T13:31:59-03:00',
    page: { size: 'A4', orientation: 'portrait', margins_mm: [20, 15, 20, 15] },
    parameters: [{ key: 'admitidos_desde', label: 'Admitidos a partir de', text: '', value: null }],
    header: [{ type: 'heading', level: 1, align: 'left', content: [{ text: 'Colaboradores ativos', marks: [] }] }],
    body: [
      {
        type: 'paragraph',
        align: 'left',
        content: [
          { text: 'Total: ', marks: [] },
          { text: '3', marks: ['bold'] },
        ],
      },
      {
        type: 'data_table',
        dataset: 'colaboradores',
        style: { lines: 'rows', striped: false, compact: false },
        columns: [
          { key: 'nome', title: 'Nome', align: 'left', width_pct: null },
          { key: 'salario', title: 'Salário', align: 'right', width_pct: null },
        ],
        items: [
          {
            type: 'group',
            level: 1,
            label: 'Departamento',
            value: cell('Comercial'),
            title: 'Departamento: Comercial',
            items: [
              { type: 'row', cells: [cell('Ana'), cell('R$ 1.000,00', '1000')] },
              { type: 'row', cells: [cell('Bia'), cell('R$ 2.000,00', '2000')] },
            ],
            subtotals: [{ key: 'folha', label: 'Folha', cell: cell('R$ 3.000,00', '3000') }],
          },
        ],
        totals: [{ key: 'folha', label: 'Folha', cell: cell('R$ 3.000,00', '3000') }],
        empty_message: null,
        shown: 2,
        total: 2,
        truncated: false,
        notice: null,
      },
    ],
    footer: [{ type: 'page_number', align: 'right' }],
    report: { id: 'r1', name: 'Colaboradores ativos', version: 3 },
    debug: null,
    ...overrides,
  }
}

describe('Lista de relatórios', () => {
  it('lista, busca sem acentos e marca os que precisam de ajustes', async () => {
    const user = userEvent.setup()
    mockFetch((url) => {
      if (url.endsWith('/reports'))
        return jsonResponse(200, [
          summary(),
          summary({ id: 'r2', code: 42, name: 'Férias vencidas', description: null, needs_attention: true }),
        ])
    })
    renderPage(<ReportsPage />, { path: '/relatorios', auth: VIEWER })

    const table = await screen.findByRole('table', { name: 'Relatórios' })
    const names = () => within(screen.getByRole('table', { name: 'Relatórios' })).getAllByRole('link').map((a) => a.textContent)
    expect(names()).toEqual(['Colaboradores ativos', 'Férias vencidas'])
    expect(within(table).getByText('Precisa de ajustes')).toBeInTheDocument()
    // O código (com 3 dígitos) na primeira coluna.
    expect(within(table).getByText('042')).toBeInTheDocument()
    // Não há mais “Arquivados”.
    expect(screen.queryByRole('button', { name: 'Arquivados' })).not.toBeInTheDocument()

    // Cada linha abre o relatório (as ações ficam na tela dele); não há mais painel ao lado.
    expect(within(table).getByRole('link', { name: 'Férias vencidas' })).toHaveAttribute('href', '/relatorios/r2')
    expect(screen.queryByRole('complementary', { name: 'Detalhes do relatório' })).not.toBeInTheDocument()

    // A busca acha pelo nome sem acentos e pelo código.
    await user.type(screen.getByRole('searchbox', { name: 'Buscar relatório' }), 'ferias')
    expect(names()).toEqual(['Férias vencidas'])
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), '042')
    expect(names()).toEqual(['Férias vencidas'])
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'xyz')
    expect(screen.getByText('Nenhum relatório encontrado para “xyz”.')).toBeInTheDocument()
  })
})

function renderRun({
  questions = [ADMITTED],
  report = detail(),
  auth = ADMIN,
  run = () => jsonResponse(200, rendered()),
}: {
  questions?: Question[]
  report?: ReportDetail
  auth?: ReturnType<typeof authenticatedAuth>
  run?: (body: Record<string, unknown>) => Response
} = {}) {
  const bodies: Record<string, unknown>[] = []
  const exports: Record<string, unknown>[] = []
  const fetchMock = mockFetch((url, init) => {
    if (url.endsWith('/reports/r1')) {
      if (init?.method === 'DELETE') return new Response(null, { status: 204 })
      return jsonResponse(200, report)
    }
    if (url.endsWith('/reports/r1/parameters')) return jsonResponse(200, questions)
    if (url.endsWith('/reports/r1/run')) {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>
      bodies.push(body)
      return run(body)
    }
    const exported = /\/reports\/r1\/export\/(pdf|excel)$/.exec(url)
    if (exported) {
      exports.push({ kind: exported[1], ...(JSON.parse(String(init?.body)) as Record<string, unknown>) })
      const extension = exported[1] === 'pdf' ? 'pdf' : 'xlsx'
      return new Response('arquivo', {
        status: 200,
        headers: {
          'Content-Disposition': `attachment; filename="001 Colaboradores ativos.${extension}"; filename*=UTF-8''001%20Colaboradores%20ativos.${extension}`,
          // O Excel cortou no limite.
          ...(extension === 'xlsx' ? { 'X-Export-Truncated': '50000/80123' } : {}),
        },
      })
    }
  })
  renderPage(<RunReportPage />, { path: '/relatorios/:id', url: '/relatorios/r1', auth })
  return { bodies, exports, fetchMock }
}

describe('Rodar relatório', () => {
  it('pergunta em formato brasileiro, roda e desenha grupos, subtotais e total', async () => {
    const user = userEvent.setup()
    const { bodies } = renderRun()

    // Com as perguntas, o código e o nome aparecem.
    const title = await screen.findByRole('heading', { name: '001 Colaboradores ativos', level: 1 })
    expect(title).not.toHaveClass('sr-only')
    // As perguntas ficam uma embaixo da outra; muitas rolam por dentro (o botão fica à vista).
    const area = screen.getByRole('form', { name: 'Perguntas do relatório' }).firstElementChild
    expect(area).toHaveClass('flex-col', 'overflow-y-auto')
    expect(area).not.toContainElement(screen.getByRole('button', { name: 'Rodar relatório' }))
    // Só o código, o nome e os filtros: sem descrição nem propriedades (pasta, banco, versão).
    expect(screen.getByRole('region', { name: 'Filtros' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Filtros', level: 2 })).toBeInTheDocument()
    expect(screen.queryByText('Por departamento')).not.toBeInTheDocument()
    expect(screen.queryByText('RH Demo')).not.toBeInTheDocument()
    const field = screen.getByLabelText('Admitidos a partir de (opcional)')
    await user.type(field, '31/02/2024')
    await user.click(screen.getByRole('button', { name: 'Rodar relatório' }))
    expect(screen.getByText('Informe uma data válida no formato DD/MM/AAAA.')).toBeInTheDocument()
    expect(bodies).toHaveLength(0)

    await user.clear(field)
    await user.type(field, '01/01/2024')
    await user.click(screen.getByRole('button', { name: 'Rodar relatório' }))

    const report = await screen.findByRole('article', { name: 'Relatório' })
    expect(bodies).toEqual([{ values: { admitidos_desde: '2024-01-01' } }])
    expect(within(report).getByRole('rowheader', { name: 'Departamento: Comercial' })).toBeInTheDocument()
    expect(within(report).getByText('Subtotal de Comercial')).toBeInTheDocument()
    expect(within(report).getByText('Total geral')).toBeInTheDocument()
    expect(within(report).getAllByText('R$ 3.000,00')).toHaveLength(2)
    expect(within(report).getByText('3')).toHaveClass('font-semibold')
    // A folha vem limpa: sem “2 registros” nem outros avisos do sistema.
    expect(within(report).queryByText(/registros/)).not.toBeInTheDocument()

    // Tela enxuta: sem “Antes de rodar, responda:”, “Gerado em…” nem “Versão… atualizado…”.
    expect(screen.queryByText(/Antes de rodar/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Gerado em/)).not.toBeInTheDocument()
    expect(screen.queryByText(/atualizado/)).not.toBeInTheDocument()
    // Com o relatório pronto, o caminho, o código e o nome saem (o título fica só para leitores
    // de tela)…
    const heading = () => screen.getByRole('heading', { name: '001 Colaboradores ativos', level: 1 })
    expect(heading()).toHaveClass('sr-only')
    expect(screen.queryByText('RH Demo')).not.toBeInTheDocument()
    // …e as perguntas saem de cena (o relatório fica em destaque)…
    expect(screen.queryByLabelText('Admitidos a partir de (opcional)')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rodar relatório' })).not.toBeInTheDocument()
    // …e não há “Alterar respostas”: “Voltar aos relatórios” leva à pasta; reabrindo, as
    // perguntas aparecem de novo.
    expect(screen.queryByRole('button', { name: 'Alterar respostas' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar aos relatórios' })).toHaveAttribute('href', '/relatorios')
  })

  it('relatório que demora: a tela de carregamento mostra o andamento real e depois o relatório', async () => {
    // O servidor manda o andamento aos poucos; o relatório só chega quando liberamos.
    let finish: () => void = () => undefined
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        const send = (line: unknown) => controller.enqueue(new TextEncoder().encode(JSON.stringify(line) + '\n'))
        const step = { type: 'progress', dataset: 1, datasets: 1, done: null, total: null, records: null }
        send({ ...step, stage: 'checking', percent: 1 })
        send({ ...step, stage: 'counting', percent: 5 })
        send({ ...step, stage: 'reading', percent: 40, done: 500, total: 1000, records: 1843200 })
        finish = () => {
          send({ type: 'result', report: rendered() })
          controller.close()
        }
      },
    })
    renderRun({
      questions: [],
      run: () => new Response(stream, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } }),
    })
    // No centro, por cima de tudo (o resto do sistema fica bloqueado), com “Cancelar”.
    expect(await screen.findByRole('dialog', { name: 'Gerando o relatório' }, { timeout: 3000 })).toBeInTheDocument()
    const panel = screen.getByRole('region', { name: 'Gerando o relatório' })
    expect(within(panel).getByRole('button', { name: 'Cancelar' })).toHaveFocus()
    expect(within(panel).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '40')
    expect(within(panel).getByText('Lendo os registros: 500 de 1.000 (de 1.843.200 encontrados)')).toBeInTheDocument()
    finish()
    expect(await screen.findByRole('article', { name: 'Relatório' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Gerando o relatório' })).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('“Cancelar” (ou Esc) para a geração e volta para onde estava', async () => {
    const user = userEvent.setup()
    const stream = () =>
      new ReadableStream<Uint8Array>({
        start(controller) {
          const step = { type: 'progress', dataset: 1, datasets: 1, done: null, total: null, records: null }
          controller.enqueue(new TextEncoder().encode(JSON.stringify({ ...step, stage: 'counting', percent: 5 }) + '\n'))
        },
      })
    const { bodies } = renderRun({
      run: () => new Response(stream(), { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } }),
    })
    await user.click(await screen.findByRole('button', { name: 'Rodar relatório' }))
    const panel = await screen.findByRole('region', { name: 'Gerando o relatório' }, { timeout: 3000 })
    await user.click(within(panel).getByRole('button', { name: 'Cancelar' }))
    expect(await screen.findByText('Geração cancelada.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    // As perguntas continuam lá para rodar de novo; Esc também cancela.
    await user.click(screen.getByRole('button', { name: 'Rodar relatório' }))
    await screen.findByRole('region', { name: 'Gerando o relatório' }, { timeout: 3000 })
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(bodies).toHaveLength(2)
  })

  it('sem perguntas, “Rodar de novo” volta à tela de entrada e roda com os dados de agora', async () => {
    const user = userEvent.setup()
    const { bodies } = renderRun({ questions: [] })
    await screen.findByRole('article', { name: 'Relatório' })
    expect(screen.queryByRole('button', { name: 'Rodar relatório' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Alterar respostas' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Rodar de novo' }))
    expect(screen.queryByRole('article', { name: 'Relatório' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Rodar relatório' }))
    await waitFor(() => expect(bodies).toEqual([{ values: {} }, { values: {} }]))
  })

  it('com perguntas, “Rodar de novo” volta aos filtros como estavam', async () => {
    const user = userEvent.setup()
    const { bodies } = renderRun({})
    await user.type(await screen.findByLabelText('Admitidos a partir de (opcional)'), '01/01/2024')
    await user.click(screen.getByRole('button', { name: 'Rodar relatório' }))
    await screen.findByRole('article', { name: 'Relatório' })
    await user.click(screen.getByRole('button', { name: 'Rodar de novo' }))
    expect(screen.queryByRole('article', { name: 'Relatório' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('Admitidos a partir de (opcional)')).toHaveValue('01/01/2024')
    expect(bodies).toHaveLength(1)
  })

  it('“Exportar” abre as opções e baixa o PDF e o Excel com as mesmas respostas da tela', async () => {
    const user = userEvent.setup()
    // O jsdom não tem os endereços de arquivo do navegador.
    Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:relatorio'), revokeObjectURL: vi.fn() })
    const clicked: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.download)
    })
    const { exports } = renderRun({ auth: authenticatedAuth(['report:run', 'report:export']) })
    await user.type(await screen.findByLabelText('Admitidos a partir de (opcional)'), '01/01/2024')
    await user.click(screen.getByRole('button', { name: 'Rodar relatório' }))
    await screen.findByRole('article', { name: 'Relatório' })
    expect(screen.queryByRole('button', { name: 'Arquivar' })).not.toBeInTheDocument()
    // Em cima: “Voltar aos relatórios” (para a pasta) e a barra com as folhas e “Exportar”.
    expect(screen.getByRole('link', { name: 'Voltar aos relatórios' })).toHaveAttribute('href', '/relatorios')
    const bar = screen.getByRole('toolbar', { name: 'Relatório pronto' })
    const exportButton = within(bar).getByRole('button', { name: 'Exportar' })
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    await user.click(exportButton)
    const menu = screen.getByRole('menu', { name: 'Exportar como' })
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      'PDFPara imprimir ou enviar · até 5.000 registros por tabela',
      'ExcelPlanilha simples para trabalhar com os dados · até 50.000 registros',
    ])
    // Esc fecha sem baixar.
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    await user.click(exportButton)
    await user.click(screen.getByRole('menuitem', { name: /^PDF/ }))
    await waitFor(() => expect(clicked).toEqual(['001 Colaboradores ativos.pdf']))
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(screen.queryByText(/de .* registros \(o limite/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Exportar' }))
    await user.click(screen.getByRole('menuitem', { name: /^Excel/ }))
    await waitFor(() => expect(clicked).toEqual(['001 Colaboradores ativos.pdf', '001 Colaboradores ativos.xlsx']))
    expect(
      screen.getByText('O Excel trouxe 50.000 de 80.123 registros (o limite do Excel). Filtre mais para trazer tudo.'),
    ).toBeInTheDocument()
    // O aviso fecha no “×”.
    await user.click(screen.getByRole('button', { name: 'Fechar aviso' }))
    expect(screen.queryByText(/registros \(o limite/)).not.toBeInTheDocument()
    expect(exports).toEqual([
      { kind: 'pdf', values: { admitidos_desde: '2024-01-01' } },
      { kind: 'excel', values: { admitidos_desde: '2024-01-01' } },
    ])
    click.mockRestore()
  })

  it('sem a permissão de exportar, não há “Exportar”', async () => {
    renderRun({ questions: [], auth: VIEWER })
    await screen.findByRole('article', { name: 'Relatório' })
    expect(screen.queryByRole('button', { name: 'Exportar' })).not.toBeInTheDocument()
  })

  it('sem perguntas, roda ao abrir', async () => {
    const { bodies } = renderRun({ questions: [] })
    expect(await screen.findByRole('article', { name: 'Relatório' })).toBeInTheDocument()
    expect(bodies).toEqual([{ values: {} }])
  })

  it('mostra o erro da API no campo da pergunta', async () => {
    const user = userEvent.setup()
    renderRun({
      run: () =>
        jsonResponse(422, {
          error: {
            code: 'invalid_parameters',
            message: 'Algumas respostas às perguntas do relatório têm problemas.',
            details: [{ path: 'values.admitidos_desde', message: 'Não pode ser no futuro.' }],
          },
        }),
    })
    await user.click(await screen.findByRole('button', { name: 'Rodar relatório' }))
    expect(await screen.findByText('Não pode ser no futuro.')).toBeInTheDocument()
    expect(screen.getByText('Algumas respostas têm problemas. Confira os campos acima.')).toBeInTheDocument()
  })

  it('relatório com pendências no catálogo não roda', async () => {
    const { bodies } = renderRun({
      questions: [],
      auth: VIEWER,
      report: detail({ errors: [{ path: 'x', message: 'O campo Salário está marcado para não ser usado.' }] }),
    })
    expect(await screen.findByText('Este relatório precisa de ajustes antes de rodar.')).toBeInTheDocument()
    expect(screen.getByText('O campo Salário está marcado para não ser usado.')).toBeInTheDocument()
    expect(screen.getByText('Peça a quem edita os relatórios.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rodar relatório' })).not.toBeInTheDocument()
    expect(bodies).toHaveLength(0)
  })

  it('sem aviso de limite; na tela do relatório não há detalhes técnicos (só no editor)', async () => {
    const { bodies } = renderRun({
      questions: [],
      run: () => {
        const report = rendered()
        const table = report.body[1]
        if (table?.type === 'data_table') {
          table.truncated = true
          table.total = 8123
          table.notice = 'Mostrando 2 de 8.123 registros.'
        }
        return jsonResponse(200, report)
      },
    })
    // O corte no limite não aparece: nem fora da folha, nem dentro dela.
    await screen.findByRole('article', { name: 'Relatório' })
    expect(screen.queryByText(/Mostrando os primeiros/)).not.toBeInTheDocument()
    expect(screen.queryByText('Mostrando 2 de 8.123 registros.')).not.toBeInTheDocument()
    // A tela do relatório não tem mais “Editar” nem “Histórico” (ficam nas ações da lista).
    expect(screen.queryByRole('link', { name: 'Editar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Histórico' })).not.toBeInTheDocument()
    // Mesmo para quem tem acesso técnico (query:debug), a tela do relatório fica limpa.
    expect(screen.queryByRole('checkbox', { name: /Mostrar detalhes técnicos/ })).not.toBeInTheDocument()
    expect(bodies).toEqual([{ values: {} }])
  })

  it('quem só roda não vê detalhes técnicos nem editar; ninguém vê “Arquivar”', async () => {
    renderRun({ questions: [], auth: VIEWER })
    await screen.findByRole('article', { name: 'Relatório' })
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Arquivar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Editar' })).not.toBeInTheDocument()
  })
})
