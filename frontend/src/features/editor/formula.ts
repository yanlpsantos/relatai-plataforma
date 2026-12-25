/**
 * “Fórmula livre” dos cálculos: o mesmo leitor do servidor (`backend/app/copilot/formula.py`),
 * para conferir enquanto a pessoa digita. Ex.: `se([Salário] > 5000; "Alto"; "Normal")`.
 *
 * Campos entre colchetes (`[Data de admissão]`), funções em português ou inglês, números, textos
 * entre aspas, datas 'AAAA-MM-DD', `+ - * /`, parênteses, comparações (`= <> > < >= <=`) e
 * `e`/`ou`/`não`. Argumentos com `;` (como no Excel; aí `1,5` é decimal) ou `,`.
 */

import type { Expr } from './calculations'

export const FUNCTIONS: Record<string, [number, number]> = {
  today: [0, 0],
  year: [1, 1],
  month: [1, 1],
  day: [1, 1],
  add_years: [2, 2],
  add_months: [2, 2],
  next_anniversary: [1, 1],
  interval_text: [2, 2],
  add_days: [2, 2],
  weekday_name: [1, 1],
  month_name: [1, 1],
  format_date: [2, 2],
  years_between: [2, 2],
  months_between: [2, 2],
  days_between: [2, 2],
  round: [2, 2],
  coalesce: [2, 10],
  concat: [2, 10],
  upper: [1, 1],
  lower: [1, 1],
  trim: [1, 1],
  if: [3, 3],
  is_empty: [1, 1],
  abs: [1, 1],
  left: [2, 2],
  right: [2, 2],
  length: [1, 1],
  first_word: [1, 1],
  last_word: [1, 1],
  text_before: [2, 2],
  text_after: [2, 2],
  remove_accents: [1, 1],
  replace: [3, 3],
}

/** Nome em português (o que a tela mostra e escreve) de cada função. */
export const PT_NAMES: Record<string, string> = {
  today: 'hoje',
  year: 'ano',
  month: 'mes',
  day: 'dia',
  add_years: 'somar_anos',
  add_months: 'somar_meses',
  next_anniversary: 'proximo_aniversario',
  interval_text: 'tempo_entre',
  add_days: 'somar_dias',
  weekday_name: 'dia_semana',
  month_name: 'nome_mes',
  format_date: 'formatar_data',
  years_between: 'anos_entre',
  months_between: 'meses_entre',
  days_between: 'dias_entre',
  round: 'arredondar',
  coalesce: 'primeiro_preenchido',
  concat: 'juntar',
  upper: 'maiusculas',
  lower: 'minusculas',
  trim: 'aparar',
  if: 'se',
  is_empty: 'vazio',
  abs: 'absoluto',
  left: 'esquerda',
  right: 'direita',
  length: 'tamanho',
  first_word: 'primeira_palavra',
  last_word: 'ultima_palavra',
  text_before: 'antes_de',
  text_after: 'depois_de',
  remove_accents: 'sem_acentos',
  replace: 'substituir',
}
const ALIASES: Record<string, string> = {
  ...Object.fromEntries(Object.entries(PT_NAMES).map(([fn, pt]) => [pt, fn])),
  dia_da_semana: 'weekday_name',
  nome_do_mes: 'month_name',
}
/** Os jeitos de escrever uma data em `formatar_data` (os mesmos da API). */
export const DATE_PATTERNS = ['dd/mm', 'mm/aaaa', 'dd/mm/aaaa', 'mês de aaaa', 'dd de mês', 'dd de mês de aaaa', 'aaaa-mm']
const OPERATORS: Record<string, string> = { '+': 'add', '-': 'subtract', '*': 'multiply', '/': 'divide' }
const COMPARISONS: Record<string, string> = { '=': 'eq', '<>': 'ne', '!=': 'ne', '>': 'gt', '<': 'lt', '>=': 'ge', '<=': 'le' }
const LOGIC: Record<string, string> = { e: 'and', and: 'and', ou: 'or', or: 'or', nao: 'not', not: 'not' }
const MAX_DEPTH = 16
export const MAX_FORMULA = 1000

export class FormulaError extends Error {}

type Token = [kind: 'number' | 'string' | 'field' | 'name' | 'op', text: string]

const TOKEN = /\s*(?:(\d+(?:[.,]\d+)?)|('[^']*'|"[^"]*"|“[^”]*”)|(\[[^\]]*\])|([\p{L}_][\p{L}\p{N}_]*)|(>=|<=|<>|!=|[-+*/(),;=<>]))/uy

const plain = (word: string) => word.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')

function tokens(text: string): Token[] {
  const outside = text.replace(/'[^']*'|"[^"]*"|“[^”]*”|\[[^\]]*\]/g, '')
  const commaDecimal = outside.includes(';')
  const out: Token[] = []
  const source = text.trimEnd()
  let position = 0
  while (position < source.length) {
    TOKEN.lastIndex = position
    const found = TOKEN.exec(source)
    if (!found || TOKEN.lastIndex === position) throw new FormulaError(`Não entendi a fórmula a partir de “${source.slice(position, position + 20)}”.`)
    const [, number, string, field, name, op] = found
    if (number !== undefined) {
      if (number.includes(',') && !commaDecimal) {
        const [whole, rest] = number.split(',')
        out.push(['number', whole!], ['op', ','], ['number', rest!])
      } else out.push(['number', number])
    } else if (string !== undefined) out.push(['string', string])
    else if (field !== undefined) out.push(['field', field])
    else if (name !== undefined) out.push(['name', name])
    else out.push(['op', op!])
    position = TOKEN.lastIndex
  }
  return out
}

class Parser {
  private index = 0
  private readonly items: Token[]

  constructor(
    text: string,
    private readonly field: (name: string) => Expr,
  ) {
    this.items = tokens(text)
  }

  private peek(offset = 0): Token | undefined {
    return this.items[this.index + offset]
  }

  private word(): string | undefined {
    const token = this.peek()
    if (!token || token[0] !== 'name') return undefined
    const following = this.peek(1)
    const key = plain(token[1])
    if (following?.[1] === '(' && key !== 'nao' && key !== 'not') return undefined
    return LOGIC[key]
  }

  private take(value?: string): Token {
    const token = this.peek()
    if (!token) throw new FormulaError('A fórmula terminou antes da hora (falta fechar algo?).')
    if (value !== undefined && token[1] !== value) throw new FormulaError(`Esperava “${value}” e veio “${token[1]}”.`)
    this.index += 1
    return token
  }

  private deeper(depth: number): number {
    if (depth > MAX_DEPTH) throw new FormulaError(`A fórmula tem níveis demais (máximo ${MAX_DEPTH}); simplifique.`)
    return depth + 1
  }

  parse(): Expr {
    const expr = this.or(0)
    const rest = this.peek()
    if (rest) throw new FormulaError(`Sobrou “${rest[1]}” no fim da fórmula.`)
    return expr
  }

  private or(depth: number): Expr {
    const items = [this.and(depth)]
    while (this.word() === 'or') {
      this.take()
      items.push(this.and(depth))
    }
    return items.length === 1 ? items[0]! : { fn: 'or', args: items }
  }

  private and(depth: number): Expr {
    const items = [this.not(depth)]
    while (this.word() === 'and') {
      this.take()
      items.push(this.not(depth))
    }
    return items.length === 1 ? items[0]! : { fn: 'and', args: items }
  }

  private not(depth: number): Expr {
    if (this.word() === 'not') {
      this.take()
      return { fn: 'not', args: [this.not(this.deeper(depth))] }
    }
    return this.comparison(depth)
  }

  private comparison(depth: number): Expr {
    const left = this.sum(depth)
    const token = this.peek()
    if (token && token[1] in COMPARISONS) {
      this.take()
      return { fn: COMPARISONS[token[1]]!, args: [left, this.sum(depth)] }
    }
    return left
  }

  private sum(depth: number): Expr {
    let left = this.product(depth)
    for (let token = this.peek(); token && (token[1] === '+' || token[1] === '-'); token = this.peek()) {
      this.take()
      left = { fn: OPERATORS[token[1]]!, args: [left, this.product(depth)] }
    }
    return left
  }

  private product(depth: number): Expr {
    let left = this.unary(depth)
    for (let token = this.peek(); token && (token[1] === '*' || token[1] === '/'); token = this.peek()) {
      this.take()
      left = { fn: OPERATORS[token[1]]!, args: [left, this.unary(depth)] }
    }
    return left
  }

  private unary(depth: number): Expr {
    if (this.peek()?.[1] === '-') {
      this.take()
      const inner = this.unary(depth)
      if ('value' in inner && typeof inner.value === 'number') return { value: -inner.value }
      return { fn: 'subtract', args: [{ value: 0 }, inner] }
    }
    return this.primary(depth)
  }

  private primary(depth: number): Expr {
    const [kind, text] = this.take()
    if (kind === 'number') {
      const number = text.replace(',', '.')
      return { value: Number(number) }
    }
    if (kind === 'string') return { value: text.slice(1, -1) }
    if (kind === 'field') {
      const name = text.slice(1, -1).trim()
      if (!name) throw new FormulaError('Há um campo vazio “[]” na fórmula.')
      return this.field(name)
    }
    if (text === '(') {
      const inner = this.or(this.deeper(depth))
      this.take(')')
      return inner
    }
    if (kind !== 'name') throw new FormulaError(`Não esperava “${text}” aqui.`)
    if (this.peek()?.[1] !== '(') {
      const key = plain(text)
      if (key === 'verdadeiro' || key === 'true') return { value: true }
      if (key === 'falso' || key === 'false') return { value: false }
      return this.field(text)
    }
    const fn = ALIASES[plain(text)] ?? plain(text)
    const arity = FUNCTIONS[fn]
    if (!arity) throw new FormulaError(`“${text}” não é uma função conhecida.`)
    this.take('(')
    const args: Expr[] = []
    if (this.peek() && this.peek()![1] !== ')') {
      args.push(this.or(this.deeper(depth)))
      while (this.peek()?.[1] === ',' || this.peek()?.[1] === ';') {
        this.take()
        args.push(this.or(this.deeper(depth)))
      }
    }
    this.take(')')
    const [low, high] = arity
    if (args.length < low || args.length > high) {
      throw new FormulaError(`${text} recebe ${low === high ? low : `de ${low} a ${high}`} argumento(s); veio ${args.length}.`)
    }
    const pattern = fn === 'format_date' ? args[1] : undefined
    if (pattern && 'value' in pattern && typeof pattern.value === 'string') {
      // “mes de aaaa”, “MM/AAAA”: o jeito oficial (com acento, minúsculas).
      const wanted = plain(pattern.value)
      args[1] = { value: DATE_PATTERNS.find((p) => plain(p) === wanted) ?? pattern.value }
    }
    return args.length > 0 ? { fn, args } : { fn }
  }
}

/** A fórmula como expressão do relatório; `field(nome)` resolve um campo (ou lança FormulaError). */
export function parseFormula(text: string, field: (name: string) => Expr): Expr {
  const trimmed = text.trim()
  if (!trimmed) throw new FormulaError('A fórmula está vazia.')
  if (trimmed.length > MAX_FORMULA) throw new FormulaError(`A fórmula pode ter no máximo ${MAX_FORMULA} caracteres.`)
  return new Parser(trimmed, field).parse()
}

const INFIX_OUT: Record<string, string> = { add: '+', subtract: '-', multiply: '*', divide: '/' }
const COMPARE_OUT: Record<string, string> = { eq: '=', ne: '<>', gt: '>', lt: '<', ge: '>=', le: '<=' }
const PRECEDENCE: Record<string, number> = { or: 1, and: 2, not: 3, ...Object.fromEntries(Object.keys(COMPARE_OUT).map((k) => [k, 4])), add: 5, subtract: 5, multiply: 6, divide: 6 }

/**
 * A expressão de volta como fórmula (para editar um cálculo pronto, inclusive os do Copilot):
 * funções em português, `;` entre argumentos, campos `[nome]` (dados por `name`).
 */
export function formulaText(expr: Expr, name: (ref: { table: string; column: string }) => string): string {
  function out(e: Expr, parent = 0): string {
    if ('field' in e) return `[${name(e.field)}]`
    if ('param' in e) return `[${e.param}]`
    if ('value' in e) {
      // Decimal com ponto: vale com qualquer separador de argumentos.
      if (typeof e.value === 'number') return String(e.value)
      if (typeof e.value === 'boolean') return e.value ? 'verdadeiro' : 'falso'
      return `"${e.value}"`
    }
    const args = e.args ?? []
    const level = PRECEDENCE[e.fn]
    if (level !== undefined) {
      let text: string
      if (e.fn === 'not') text = `não ${out(args[0]!, level)}`
      else if (e.fn === 'and' || e.fn === 'or') text = args.map((a) => out(a, level)).join(e.fn === 'and' ? ' e ' : ' ou ')
      else {
        const symbol = INFIX_OUT[e.fn] ?? COMPARE_OUT[e.fn]!
        // O lado direito de − e ÷ precisa de parênteses no mesmo nível: a − (b − c).
        text = `${out(args[0]!, level)} ${symbol} ${out(args[1]!, e.fn === 'subtract' || e.fn === 'divide' ? level + 1 : level)}`
      }
      return level < parent ? `(${text})` : text
    }
    return `${PT_NAMES[e.fn] ?? e.fn}(${args.map((a) => out(a)).join('; ')})`
  }
  return out(expr)
}
