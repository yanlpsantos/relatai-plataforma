import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ReportView } from './ReportView'
import type { RenderedReport } from './types'

const cell = (text: string) => ({ text, value: text })

function report(rows: number): RenderedReport {
  return {
    schema_version: 1,
    generated_at: '2026-10-01T10:00:00-03:00',
    page: { size: 'A4', orientation: 'portrait', margins_mm: [20, 15, 20, 15] },
    parameters: [],
    header: [{ type: 'heading', level: 1, align: 'left', content: [{ text: 'Relação', marks: [] }] }],
    body: [
      {
        type: 'data_table',
        dataset: 'd',
        style: { lines: 'rows', striped: false, compact: false },
        columns: [{ key: 'nome', title: 'Nome', align: 'left', width_pct: null }],
        items: Array.from({ length: rows }, (_, i) => ({ type: 'row' as const, cells: [cell(`Pessoa ${i + 1}`)] })),
        totals: [],
        empty_message: null,
        shown: rows,
        total: rows,
        truncated: false,
        notice: null,
      },
    ],
    footer: [{ type: 'page_number', align: 'right' }],
    report: null,
    debug: null,
  }
}

/** O jsdom não diagrama: cada linha “mede” 200 px, o cabeçalho e o rodapé 50 px. */
function fakeHeights() {
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const size = this.matches('[data-piece]') ? 200 : this.matches('[data-band]') ? 50 : 0
    return { height: size, width: 100, top: 0, left: 0, right: 100, bottom: size, x: 0, y: 0, toJSON: () => ({}) }
  })
}

afterEach(() => vi.restoreAllMocks())

describe('Relatório em folhas', () => {
  it('uma folha inteira mesmo com um registro só', () => {
    fakeHeights()
    render(<ReportView report={report(1)} />)
    const pages = within(screen.getByRole('article', { name: 'Relatório' })).getAllByRole('region')
    expect(pages.map((page) => page.getAttribute('aria-label'))).toEqual(['Página 1 de 1'])
    // Tamanho de uma A4 em pé (210 × 297 mm), mesmo quase vazia.
    const page = pages[0] as HTMLElement
    expect(parseFloat(page.style.width)).toBeCloseTo((210 * 96) / 25.4, 1)
    expect(parseFloat(page.style.minHeight)).toBeCloseTo((297 * 96) / 25.4, 1)
  })

  it('uma folha por vez, com ‹ 1/3 › para trocar; cabeçalho, rodapé e títulos das colunas em todas', async () => {
    const user = userEvent.setup()
    fakeHeights()
    render(<ReportView report={report(10)} />)
    const article = screen.getByRole('article', { name: 'Relatório' })
    const pager = screen.getByRole('navigation', { name: 'Folhas do relatório' })
    const previous = within(pager).getByRole('button', { name: 'Folha anterior' })
    const next = within(pager).getByRole('button', { name: 'Próxima folha' })
    // Área útil ≈ 1123 − 151 (margens) − 62 − 62 (cabeçalho e rodapé) = 848 px: 4 linhas de 200 por folha.
    const check = (number: number, rows: string[]) => {
      const page = within(article).getByRole('region')
      expect(page).toHaveAccessibleName(`Página ${number} de 3`)
      expect(within(pager).getByRole('textbox', { name: 'Ir para a folha' })).toHaveValue(String(number))
      expect(within(pager).getByLabelText(`Folha ${number} de 3`)).toHaveTextContent('/ 3')
      expect(within(page).getByRole('heading', { name: 'Relação' })).toBeInTheDocument()
      expect(within(page).getByRole('columnheader', { name: 'Nome' })).toBeInTheDocument()
      expect(within(page).getByText(`Página ${number} de 3`)).toBeInTheDocument()
      expect(within(page).getAllByRole('cell').map((c) => c.textContent)).toEqual(rows)
    }
    check(1, ['Pessoa 1', 'Pessoa 2', 'Pessoa 3', 'Pessoa 4'])
    expect(previous).toBeDisabled()
    await user.click(next)
    check(2, ['Pessoa 5', 'Pessoa 6', 'Pessoa 7', 'Pessoa 8'])
    // Setas do teclado também trocam.
    await user.keyboard('{ArrowRight}')
    check(3, ['Pessoa 9', 'Pessoa 10'])
    // Sem mensagens do sistema na folha (nem “10 registros”).
    expect(within(article).queryByText(/registros/)).not.toBeInTheDocument()
    expect(next).toBeDisabled()
    await user.keyboard('{ArrowLeft}')
    check(2, ['Pessoa 5', 'Pessoa 6', 'Pessoa 7', 'Pessoa 8'])
    // Primeira, última e digitando o número.
    await user.click(within(pager).getByRole('button', { name: 'Última folha' }))
    check(3, ['Pessoa 9', 'Pessoa 10'])
    await user.click(within(pager).getByRole('button', { name: 'Primeira folha' }))
    check(1, ['Pessoa 1', 'Pessoa 2', 'Pessoa 3', 'Pessoa 4'])
    const field = within(pager).getByRole('textbox', { name: 'Ir para a folha' })
    await user.clear(field)
    await user.type(field, '2{Enter}')
    check(2, ['Pessoa 5', 'Pessoa 6', 'Pessoa 7', 'Pessoa 8'])
  })

  it('relatório grande: a folha 1 aparece logo e as próximas vão sendo montadas em blocos', async () => {
    fakeHeights()
    // 7.000 linhas, 4 por folha → 1.750 folhas, medidas em 3 blocos.
    render(<ReportView report={report(7000)} />)
    const pager = screen.getByRole('navigation', { name: 'Folhas do relatório' })
    expect(within(screen.getByRole('article', { name: 'Relatório' })).getByRole('region')).toHaveAccessibleName(/^Página 1 de/)
    expect(within(pager).getByLabelText(/montando as próximas/)).toBeInTheDocument()
    await waitFor(() => expect(within(pager).getByLabelText('Folha 1 de 1.750')).toBeInTheDocument())
    expect(within(pager).getByLabelText('Folha 1 de 1.750')).toHaveTextContent('/ 1.750')
    expect(within(pager).queryByLabelText(/montando/)).not.toBeInTheDocument()
  })

  it('uma página por grupo e as cores das regras', async () => {
    const user = userEvent.setup()
    fakeHeights()
    const grouped = report(0)
    const table = grouped.body[0] as Extract<RenderedReport['body'][number], { type: 'data_table' }>
    const group = (name: string) => ({
      type: 'group' as const,
      level: 1,
      label: 'Departamento',
      value: cell(name),
      title: `Departamento: ${name}`,
      items: [{ type: 'row' as const, cells: [cell(`Pessoa de ${name}`)], tones: ['red' as const] }],
      subtotals: [],
    })
    table.items = [group('Vendas'), group('TI')]
    table.page_per_group = true
    render(<ReportView report={grouped} />)
    const article = screen.getByRole('article', { name: 'Relatório' })
    expect(within(article).getByRole('region')).toHaveAccessibleName('Página 1 de 2')
    expect(within(article).getByText('Pessoa de Vendas')).toHaveClass('text-red-700')
    expect(within(article).queryByText('Pessoa de TI')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Próxima folha' }))
    expect(within(article).getByText('Departamento: TI')).toBeInTheDocument()
  })

  it('com uma folha só, não há setas; rodar de novo volta para a primeira folha', async () => {
    const user = userEvent.setup()
    fakeHeights()
    const { rerender } = render(<ReportView report={report(10)} />)
    await user.click(screen.getByRole('button', { name: 'Próxima folha' }))
    expect(screen.getByRole('region')).toHaveAccessibleName('Página 2 de 3')
    rerender(<ReportView report={report(9)} />)
    expect(screen.getByRole('region')).toHaveAccessibleName('Página 1 de 3')
    rerender(<ReportView report={report(2)} />)
    expect(screen.queryByRole('navigation', { name: 'Folhas do relatório' })).not.toBeInTheDocument()
  })

  it('tela do relatório pronto: a folha inteira cabe na área, com a barra em cima e “Tamanho real”', async () => {
    const user = userEvent.setup()
    fakeHeights()
    window.localStorage.clear()
    // A área da folha: 1.000 × 600 px (a A4 em pé tem ~794 × 1.123).
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(private readonly callback: ResizeObserverCallback) {}
        observe() {
          this.callback([{ contentRect: { width: 1000, height: 600 } } as ResizeObserverEntry], this as never)
        }
        disconnect() {}
      },
    )
    render(<ReportView report={report(10)} fit lead={<a href="/relatorios">Voltar</a>} tools={<button type="button">Exportar</button>} />)
    const bar = screen.getByRole('toolbar', { name: 'Relatório pronto' })
    expect(within(bar).getByRole('navigation', { name: 'Folhas do relatório' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar' })).toBeInTheDocument()
    expect(within(bar).getByRole('button', { name: 'Exportar' })).toBeInTheDocument()
    const article = screen.getByRole('article', { name: 'Relatório' })
    const zoom = () => Number(article.style.zoom)
    expect(zoom()).toBeCloseTo((600 - 36) / ((297 * 96) / 25.4), 3)
    // Tamanho real: a folha na largura (rola só dentro da área); a escolha fica guardada.
    await user.click(within(bar).getByRole('button', { name: 'Tamanho real' }))
    expect(zoom()).toBe(1)
    expect(window.localStorage.getItem('relatai:report-real-size')).toBe('1')
    await user.click(within(bar).getByRole('button', { name: 'Folha inteira' }))
    expect(zoom()).toBeLessThan(1)
    vi.unstubAllGlobals()
  })

  it('gráfico: o desenho do servidor como imagem (sem rodar nada) e os valores em texto', () => {
    fakeHeights()
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 300"><script>alert(1)</script></svg>'
    const base = report(1)
    base.body.push({
      type: 'chart',
      kind: 'bar',
      title: 'Pessoas por departamento',
      group_label: 'Departamento',
      value_label: 'Quantidade',
      format: 'integer',
      show_values: true,
      points: [
        { label: 'Vendas', value: 12, text: '12' },
        { label: 'RH', value: 3, text: '3' },
      ],
      notice: '2 grupos menores aparecem juntos em “Outros”.',
      svg,
    })
    render(<ReportView report={base} />)
    const image = screen.getByRole('img', { name: 'Pessoas por departamento' })
    expect(image.getAttribute('src')).toBe(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`)
    expect(image).toHaveAttribute('width', '640')
    expect(image).toHaveAttribute('height', '300')
    expect(document.querySelector('script')).toBeNull()
    expect(screen.getByText('Vendas: 12')).toBeInTheDocument()
    expect(screen.getByText('2 grupos menores aparecem juntos em “Outros”.')).toBeInTheDocument()
  })
})

describe('Relatório em planilha (formato Excel)', () => {
  it('uma grade como no Excel: letras, títulos, número das linhas, 300 por vez', async () => {
    const user = userEvent.setup()
    const sheet = report(700)
    sheet.page = { ...sheet.page, output: 'excel' }
    render(<ReportView report={sheet} />)
    expect(screen.queryByRole('article', { name: 'Relatório' })).not.toBeInTheDocument()
    const grid = screen.getByRole('region', { name: 'Planilha' })
    expect(within(grid).getByRole('columnheader', { name: 'Nome' })).toBeInTheDocument()
    expect(within(grid).getByText('A')).toBeInTheDocument()
    expect(within(grid).getByText('Pessoa 300')).toBeInTheDocument()
    expect(within(grid).queryByText('Pessoa 301')).not.toBeInTheDocument()
    expect(within(grid).getByText(/Na tela: 300 de 700 linhas\. O Excel baixado traz todas\./)).toBeInTheDocument()
    await user.click(within(grid).getByRole('button', { name: 'Mostrar mais' }))
    expect(within(grid).getByText('Pessoa 700')).toBeInTheDocument()
    expect(within(grid).queryByRole('button', { name: 'Mostrar mais' })).not.toBeInTheDocument()
  })
})

describe('Tamanho da letra', () => {
  it('o conteúdo da folha acompanha o tamanho escolhido (11 = 11/9 do padrão)', () => {
    fakeHeights()
    const bigger = report(1)
    bigger.page = { ...bigger.page, font_size: 11 }
    render(<ReportView report={bigger} />)
    const page = screen.getByRole('region', { name: 'Página 1 de 1' })
    const content = page.querySelector<HTMLElement>(':scope > div')!
    expect(Number(content.style.zoom)).toBeCloseTo(11 / 9, 3)
    expect(parseFloat(content.style.width)).toBeCloseTo((100 * 9) / 11, 3)
  })
})
