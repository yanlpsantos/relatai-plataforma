import { describe, expect, it } from 'vitest'

import type { Expr } from './calculations'
import { FormulaError, formulaText, parseFormula } from './formula'

const salary = { field: { table: 'root', column: 'salary' } }
const admission = { field: { table: 'root', column: 'admission_date' } }
const fields: Record<string, Expr> = { Salário: salary, salario: salary, Admissão: admission }
const field = (name: string): Expr => {
  const found = fields[name]
  if (!found) throw new FormulaError(`sem ${name}`)
  return found
}
const name = (ref: { column: string }) => (ref.column === 'salary' ? 'Salário' : 'Admissão')

describe('fórmula livre (o mesmo leitor do servidor)', () => {
  it('lê contas, condições, funções em português e “;” com vírgula decimal', () => {
    expect(parseFormula('[Salário] * 12 + 1.5', field)).toEqual({
      fn: 'add',
      args: [{ fn: 'multiply', args: [salary, { value: 12 }] }, { value: 1.5 }],
    })
    expect(parseFormula('se([Salário] >= 1,5; “Alto”; "Baixo")', field)).toEqual({
      fn: 'if',
      args: [{ fn: 'ge', args: [salary, { value: 1.5 }] }, { value: 'Alto' }, { value: 'Baixo' }],
    })
    expect((parseFormula('se(não vazio([Admissão]) e anos_entre([Admissão]; hoje()) > 5 ou salario <> 0; 1; 0)', field) as { args: Expr[] }).args[0]).toEqual({
      fn: 'or',
      args: [
        {
          fn: 'and',
          args: [
            { fn: 'not', args: [{ fn: 'is_empty', args: [admission] }] },
            { fn: 'gt', args: [{ fn: 'years_between', args: [admission, { fn: 'today' }] }, { value: 5 }] },
          ],
        },
        { fn: 'ne', args: [salary, { value: 0 }] },
      ],
    })
    expect(parseFormula('MÊS([Admissão])', field)).toEqual({ fn: 'month', args: [admission] })
    expect(parseFormula('round(salario, 2)', field)).toEqual({ fn: 'round', args: [salary, { value: 2 }] })
  })

  it('explica o que está errado', () => {
    for (const [text, message] of [
      ['', 'vazia'],
      ['[Salário] +', 'terminou antes'],
      ['[Salário] )', 'Sobrou'],
      ['raiz([Salário])', 'não é uma função conhecida'],
      ['ano([Admissão]; 1)', 'recebe 1 argumento'],
      ['[Salário] $ 2', 'Não entendi'],
      ['[]', 'campo vazio'],
      ['[Bônus]', 'sem Bônus'],
    ] as const) {
      expect(() => parseFormula(text, field)).toThrow(message)
    }
  })

  it('formatar_data aceita o jeito sem acento e em maiúsculas', () => {
    expect(parseFormula('formatar_data([Admissão]; "MES DE AAAA")', field)).toEqual({
      fn: 'format_date',
      args: [admission, { value: 'mês de aaaa' }],
    })
  })

  it('volta a ser texto (para editar um cálculo pronto) e lê igual', () => {
    const samples = [
      'se([Salário] > 5000; "Alto"; se([Salário] >= 3000 e não vazio([Admissão]); "Médio"; "Baixo"))',
      '[Salário] - ([Salário] - 100) / 2',
      'somar_anos([Admissão]; ano(hoje()) - ano([Admissão]))',
      'juntar(maiusculas(esquerda([Salário]; 1)); "."; tamanho([Salário]))',
      'arredondar([Salário] * 1.5; 2)',
      'tempo_entre(hoje(); proximo_aniversario([Admissão]))',
      'juntar(anos_entre([Admissão]; hoje()); " anos")',
      'formatar_data(somar_dias([Admissão]; 90); "dd/mm/aaaa")',
      'juntar(primeira_palavra(sem_acentos([Salário])); " "; ultima_palavra([Salário]))',
      'substituir(depois_de([Salário]; "@"); "."; "-")',
    ]
    for (const text of samples) {
      const expr = parseFormula(text, field)
      expect(formulaText(expr, name)).toBe(text)
      expect(parseFormula(formulaText(expr, name), field)).toEqual(expr)
    }
  })
})
