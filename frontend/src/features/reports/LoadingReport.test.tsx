import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { LoadingReport } from './LoadingReport'

describe('tela de carregamento', () => {
  it('mostra a porcentagem real, a etapa com os números do banco e as etapas concluídas', () => {
    render(
      <LoadingReport
        progress={{ stage: 'reading', percent: 47, dataset: 1, datasets: 1, done: 500, total: 1000, records: 1843200 }}
      />,
    )
    const panel = screen.getByRole('region', { name: 'Gerando o relatório' })
    expect(within(panel).getByRole('progressbar', { name: 'Andamento' })).toHaveAttribute('aria-valuenow', '47')
    expect(within(panel).getByText('47%')).toBeInTheDocument()
    expect(within(panel).getByText('Lendo os registros: 500 de 1.000 (de 1.843.200 encontrados)')).toBeInTheDocument()
    const steps = within(panel).getAllByRole('listitem')
    expect(steps.map((s) => s.textContent)).toEqual([
      'Conferir o relatório',
      'Contar os registros',
      'Ler os registros',
      'Calcular subtotais e totais',
      'Montar o relatório',
      'Receber os registros',
    ])
    expect(within(steps[0]!).getByLabelText('Concluída')).toBeInTheDocument()
    expect(within(steps[1]!).getByLabelText('Concluída')).toBeInTheDocument()
    expect(steps[2]).toHaveAttribute('aria-current', 'step')
    expect(within(steps[3]!).queryByLabelText('Concluída')).not.toBeInTheDocument()
  })

  it('nos totais, diz de quantos registros', () => {
    render(<LoadingReport progress={{ stage: 'totals', percent: 70, dataset: 2, datasets: 3, done: null, total: null, records: 1843200 }} />)
    expect(screen.getByText(/Calculando subtotais e totais de 1\.843\.200 registros…/)).toHaveTextContent('conjunto 2 de 3')
  })
})
