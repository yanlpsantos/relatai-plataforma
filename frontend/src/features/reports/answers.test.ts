import { describe, expect, it } from 'vitest'

import { collectAnswers, convertDraft, countValues, initialDraft, joinValues, parseDate, parseNumber, splitValues } from './answers'
import type { Question } from './types'

function question(overrides: Partial<Question> = {}): Question {
  return {
    key: 'q',
    label: 'Pergunta',
    type: 'text',
    required: true,
    multiple: false,
    options: null,
    default: null,
    ...overrides,
  }
}

describe('respostas no formato brasileiro', () => {
  it('entende datas DD/MM/AAAA e recusa as que não existem', () => {
    expect(parseDate('31/12/2025')).toBe('2025-12-31')
    expect(parseDate('1/2/2024')).toBe('2024-02-01')
    expect(parseDate('29022024')).toBe('2024-02-29')
    expect(parseDate('29/02/2025')).toBeNull()
    expect(parseDate('2025-12-31')).toBeNull()
    expect(parseDate('ontem')).toBeNull()
  })

  it('entende números com vírgula decimal e ponto de milhar', () => {
    expect(parseNumber('1.234,56', false)).toBe('1234.56')
    expect(parseNumber('1234,5', false)).toBe('1234.5')
    expect(parseNumber('1.500', true)).toBe('1500')
    expect(parseNumber('-12', true)).toBe('-12')
    expect(parseNumber('10,5', true)).toBeNull()
    expect(parseNumber('1.5', false)).toBeNull() // ambíguo: no Brasil o ponto é de milhar
    expect(parseNumber('12a', false)).toBeNull()
  })

  it('converte cada tipo para o formato da API', () => {
    expect(convertDraft(question({ type: 'date' }), '05/01/2026')).toEqual({ value: '2026-01-05' })
    expect(convertDraft(question({ type: 'integer' }), '1.500')).toEqual({ value: 1500 })
    expect(convertDraft(question({ type: 'decimal' }), '2.500,75')).toEqual({ value: '2500.75' })
    expect(convertDraft(question({ type: 'datetime' }), '31/12/2025 08:30')).toEqual({ value: '2025-12-31T08:30' })
    expect(convertDraft(question({ type: 'time' }), '7:05')).toEqual({ value: '07:05' })
    expect(convertDraft(question({ type: 'boolean' }), 'false')).toEqual({ value: false })
    expect(convertDraft(question({ type: 'date' }), '32/01/2026')).toEqual({
      error: 'Informe uma data válida no formato DD/MM/AAAA.',
    })
  })

  it('manda o valor original da opção e a lista de vários valores', () => {
    const status = question({
      options: [
        { value: 'ACTIVE', label: 'Ativo' },
        { value: 'LEAVE', label: 'Afastado' },
      ],
      multiple: true,
    })
    expect(convertDraft(status, ['ACTIVE', 'LEAVE'])).toEqual({ value: ['ACTIVE', 'LEAVE'] })
    // Digitado com vírgulas: pelo valor ou pelo nome da opção (sem acento nem maiúscula).
    expect(convertDraft(status, 'ACTIVE, afastado, Ativo')).toEqual({ value: ['ACTIVE', 'LEAVE'] })
    expect(convertDraft(status, 'ACTIVE, Demitido')).toEqual({ error: '“Demitido” não é uma das opções.' })
    const code = question({ type: 'integer', options: [{ value: 10, label: 'Matriz' }] })
    expect(convertDraft(code, '10')).toEqual({ value: 10 })
    const ids = question({ type: 'integer', multiple: true })
    expect(convertDraft(ids, '1\n 2 \n\n3')).toEqual({ value: [1, 2, 3] })
    expect(convertDraft(ids, '1\nx')).toEqual({ error: '“x”: Informe um número inteiro, por exemplo 1500.' })
  })

  it('em branco: opcional fica de fora, obrigatória avisa', () => {
    const { values, errors } = collectAnswers(
      [question({ key: 'a', required: false }), question({ key: 'b', label: 'Departamento' })],
      { a: '  ', b: '' },
    )
    expect(values).toEqual({})
    expect(errors).toEqual({ b: 'Informe “Departamento”.' })
  })

  it('mostra os padrões da API no formato da tela', () => {
    expect(initialDraft(question({ type: 'date', default: '2026-09-01' }))).toBe('01/09/2026')
    expect(initialDraft(question({ type: 'decimal', default: '1500.5' }))).toBe('1500,5')
    expect(initialDraft(question({ type: 'boolean', default: true }))).toBe('true')
    expect(initialDraft(question({ options: [{ value: 1, label: 'Um' }, { value: 2, label: 'Dois' }], multiple: true, default: [1, 2] }))).toBe('1, 2')
    expect(initialDraft(question({ type: 'date', multiple: true, default: ['2026-01-02'] }))).toBe('02/01/2026')
  })
})

describe('vários valores separados por vírgula', () => {
  it('lê vírgulas (com ou sem espaço), ponto e vírgula e linhas; vazios e repetidos saem', () => {
    const ids = question({ type: 'integer', multiple: true })
    expect(convertDraft(ids, '1016,1017,2025,3040,4050')).toEqual({ value: [1016, 1017, 2025, 3040, 4050] })
    expect(convertDraft(ids, ' 1016 , 1017;;2025,\n1016,, ')).toEqual({ value: [1016, 1017, 2025] })
    expect(convertDraft(ids, '1016, abc')).toEqual({ error: '“abc”: Informe um número inteiro, por exemplo 1500.' })
    expect(convertDraft({ ...ids, required: false }, ' , ,')).toBeUndefined() // opcional e vazio: em branco
    expect(convertDraft(ids, ' , ')).toEqual({ error: 'Informe “Pergunta”.' })
    expect(countValues('integer', '1016, 1017,1016')).toBe(2)
  })

  it('texto com vírgula vai entre aspas; números com casas decimais separam por ponto e vírgula', () => {
    expect(splitValues('text', '"Silva, João", Souza')).toEqual(['Silva, João', 'Souza'])
    expect(joinValues('text', ['Silva, João', 'Souza', 'Souza'])).toBe('"Silva, João", Souza')
    expect(convertDraft(question({ type: 'decimal', multiple: true }), '1.234,56; 2,5')).toEqual({ value: ['1234.56', '2.5'] })
    expect(joinValues('decimal', ['1,5', '2'])).toBe('1,5; 2')
    expect(initialDraft(question({ type: 'integer', multiple: true, default: [1016, 1017] }))).toBe('1016, 1017')
  })
})
