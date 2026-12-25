import { describe, expect, it } from 'vitest'

import { paginate } from './paginate'

describe('paginate', () => {
  it('sempre tem pelo menos uma folha, mesmo sem nada', () => {
    expect(paginate([], { heights: [], tableExtra: {}, available: 100 })).toEqual([[]])
  })

  it('pula para a folha seguinte quando o pedaço não cabe (sem cortar ao meio)', () => {
    const pieces = [{}, {}, {}, {}]
    expect(paginate(pieces, { heights: [40, 40, 40, 150], tableExtra: {}, available: 100 })).toEqual([[0, 1], [2], [3]])
  })

  it('a tabela que continua na folha seguinte conta de novo os títulos das colunas', () => {
    const rows = Array.from({ length: 5 }, () => ({ table: 0 }))
    // 20 de títulos + 3 linhas de 25 = 95 cabe; a 4ª linha vai para a próxima folha, com os títulos de novo.
    expect(paginate(rows, { heights: [25, 25, 25, 25, 25], tableExtra: { 0: 20 }, available: 100 })).toEqual([
      [0, 1, 2],
      [3, 4],
    ])
  })

  it('o título de um grupo não fica sozinho no pé da folha', () => {
    const pieces = [{ table: 0 }, { table: 0, keepWithNext: true }, { table: 0 }]
    expect(paginate(pieces, { heights: [60, 20, 30], tableExtra: { 0: 0 }, available: 100 })).toEqual([[0], [1, 2]])
  })

  it('quebra de página abre folha nova', () => {
    const pieces = [{}, { breakBefore: true }, { breakBefore: true }]
    expect(paginate(pieces, { heights: [10, 10, 10], tableExtra: {}, available: 100 })).toEqual([[0], [1], [2]])
  })
})
