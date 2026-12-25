/**
 * Cálculos guiados: a pessoa escolhe um modelo (“tempo desde uma data”, “juntar textos”…) e o
 * editor monta a expressão fechada que a API aceita (nunca fórmula digitada). Um cálculo feito
 * fora do editor que não bate com nenhum modelo continua valendo, só não é editado aqui.
 */

import type { Dataset, FieldRef } from './definition'
import type { FieldType } from './filters'
import type { TableLookup } from './resolve'
import { tableOf } from './resolve'

export type Expr =
  | { field: FieldRef }
  | { value: string | number | boolean }
  | { param: string }
  | { fn: string; args?: Expr[] }

export type Unit = 'years' | 'months' | 'days'
export type DatePart = 'year' | 'month' | 'day'
/** Aniversário de uma data: o deste ano ou o próximo (a partir de hoje). */
export type Anniversary = 'this_year' | 'next'
export type MathOp = 'add' | 'subtract' | 'multiply' | 'divide'
export type Operand = { field: FieldRef } | { value: number }

export type CalcSpec =
  | { template: 'elapsed'; from: FieldRef; unit: Unit }
  | { template: 'date_diff'; start: FieldRef; end: FieldRef; unit: Unit }
  | { template: 'date_part'; of: FieldRef; part: DatePart }
  | { template: 'anniversary'; of: FieldRef; when: Anniversary }
  /** Fórmula livre: qualquer conta (a expressão já montada a partir do texto). */
  | { template: 'formula'; expr: Expr }
  | { template: 'concat'; parts: FieldRef[]; separator: string }
  | { template: 'math'; left: Operand; op: MathOp; right: Operand; decimals: number | null }

export const TEMPLATES: { template: CalcSpec['template']; title: string; example: string }[] = [
  { template: 'elapsed', title: 'Tempo desde uma data até hoje', example: 'Ex.: anos de casa, idade' },
  { template: 'date_diff', title: 'Diferença entre duas datas', example: 'Ex.: dias entre admissão e desligamento' },
  { template: 'date_part', title: 'Ano, mês ou dia de uma data', example: 'Ex.: ano de admissão' },
  { template: 'anniversary', title: 'Aniversário de uma data', example: 'Ex.: data da comemoração do tempo de casa, aniversário' },
  { template: 'formula', title: 'Fórmula livre (qualquer conta)', example: 'Ex.: se([Salário] > 5000; "Alto"; "Normal"), [Salário] * 12 + [Bônus]' },
  { template: 'concat', title: 'Juntar textos', example: 'Ex.: nome e sobrenome, “Cidade - UF”' },
  { template: 'math', title: 'Conta entre números', example: 'Ex.: salário × 12, bônus ÷ salário' },
]

export const UNIT_LABELS: Record<Unit, string> = { years: 'Anos', months: 'Meses', days: 'Dias' }
export const MATH_LABELS: Record<MathOp, string> = { add: '+ (somar)', subtract: '− (subtrair)', multiply: '× (multiplicar)', divide: '÷ (dividir)' }
export const MAX_CONCAT = 5

const FN_OF_UNIT: Record<Unit, string> = { years: 'years_between', months: 'months_between', days: 'days_between' }
const UNIT_OF_FN: Record<string, Unit> = { years_between: 'years', months_between: 'months', days_between: 'days' }

export function buildExpr(spec: CalcSpec): Expr {
  switch (spec.template) {
    case 'formula':
      return spec.expr
    case 'elapsed':
      return { fn: FN_OF_UNIT[spec.unit], args: [{ field: spec.from }, { fn: 'today', args: [] }] }
    case 'date_diff':
      return { fn: FN_OF_UNIT[spec.unit], args: [{ field: spec.start }, { field: spec.end }] }
    case 'date_part':
      return { fn: spec.part, args: [{ field: spec.of }] }
    case 'anniversary': {
      const date: Expr = { field: spec.of }
      const today: Expr = { fn: 'today', args: [] }
      // Neste ano: a data mais (ano de hoje − ano da data) anos. O próximo: mais (anos completos + 1).
      const years: Expr =
        spec.when === 'this_year'
          ? { fn: 'subtract', args: [{ fn: 'year', args: [today] }, { fn: 'year', args: [date] }] }
          : { fn: 'add', args: [{ fn: 'years_between', args: [date, today] }, { value: 1 }] }
      return { fn: 'add_years', args: [date, years] }
    }
    case 'concat': {
      const args: Expr[] = []
      spec.parts.forEach((part, index) => {
        if (index > 0 && spec.separator) args.push({ value: spec.separator })
        args.push({ field: part })
      })
      return { fn: 'concat', args }
    }
    case 'math': {
      const inner: Expr = { fn: spec.op, args: [spec.left, spec.right] }
      return spec.decimals === null ? inner : { fn: 'round', args: [inner, { value: spec.decimals }] }
    }
  }
}

/** Mesma expressão (sem diferença entre `args: []` e sem `args`, como a API grava `today`). */
function sameExpr(a: Expr, b: Expr): boolean {
  const plain = (e: Expr): unknown =>
    'fn' in e ? { fn: e.fn, args: (e.args ?? []).map(plain) } : 'field' in e ? { field: { table: e.field.table, column: e.field.column } } : e
  return JSON.stringify(plain(a)) === JSON.stringify(plain(b))
}

const isField = (expr: Expr | undefined): expr is { field: FieldRef } => Boolean(expr && 'field' in expr)
const isFn = (expr: Expr | undefined, fn?: string): expr is { fn: string; args?: Expr[] } =>
  Boolean(expr && 'fn' in expr && (fn === undefined || expr.fn === fn))

function operand(expr: Expr | undefined): Operand | null {
  if (isField(expr)) return expr
  if (expr && 'value' in expr && typeof expr.value === 'number') return { value: expr.value }
  return null
}

/** Expressão → modelo do assistente (null se foi feita fora do editor). */
export function recognize(expr: Expr): CalcSpec | null {
  if (!isFn(expr)) return null
  const args = expr.args ?? []
  const unit = UNIT_OF_FN[expr.fn]
  if (unit && args.length === 2 && isField(args[0])) {
    if (isFn(args[1], 'today') && (args[1].args ?? []).length === 0) return { template: 'elapsed', from: args[0].field, unit }
    if (isField(args[1])) return { template: 'date_diff', start: args[0].field, end: args[1].field, unit }
  }
  if ((expr.fn === 'year' || expr.fn === 'month' || expr.fn === 'day') && args.length === 1 && isField(args[0])) {
    return { template: 'date_part', of: args[0].field, part: expr.fn }
  }
  if (expr.fn === 'add_years' && isField(args[0])) {
    const of = args[0].field
    // Só o que este assistente monta (o mesmo da IA); outra conta com add_years fica só leitura.
    const when = (['this_year', 'next'] as const).find((w) => sameExpr(buildExpr({ template: 'anniversary', of, when: w }), expr))
    return when ? { template: 'anniversary', of, when } : null
  }
  if (expr.fn === 'concat') {
    const parts = args.filter(isField).map((a) => a.field)
    const separators = args.filter((a) => !isField(a))
    const separator = separators[0] && 'value' in separators[0] && typeof separators[0].value === 'string' ? separators[0].value : ''
    const rebuilt = buildExpr({ template: 'concat', parts, separator })
    if (parts.length >= 2 && JSON.stringify(rebuilt) === JSON.stringify(expr)) return { template: 'concat', parts, separator }
    return null
  }
  let inner = expr
  let decimals: number | null = null
  if (expr.fn === 'round' && args.length === 2 && isFn(args[0]) && args[1] && 'value' in args[1] && typeof args[1].value === 'number') {
    inner = args[0]
    decimals = args[1].value
  }
  if (isFn(inner) && ['add', 'subtract', 'multiply', 'divide'].includes(inner.fn)) {
    const [a, b] = inner.args ?? []
    const left = operand(a)
    const right = operand(b)
    if (left && right) return { template: 'math', left, op: inner.fn as MathOp, right, decimals }
  }
  return null
}

// --- A conta em português (para ver como o resultado é obtido) ---------------------------------

const INFIX: Record<string, string> = { add: '+', subtract: '−', multiply: '×', divide: '÷' }
const COMPARE: Record<string, string> = { eq: '=', ne: '≠', gt: '>', lt: '<', ge: '≥', le: '≤' }
/** Funções que dão uma condição: só valem dentro do se(…). */
export const CONDITION_FNS = new Set(['eq', 'ne', 'gt', 'lt', 'ge', 'le', 'and', 'or', 'not', 'is_empty'])
const BETWEEN: Record<string, string> = {
  years_between: 'anos completos',
  months_between: 'meses completos',
  days_between: 'dias',
}
const PART_OF: Record<string, string> = { year: 'ano', month: 'mês', day: 'dia' }

function brDate(value: string): string | null {
  const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  return found ? `${found[3]}/${found[2]}/${found[1]}` : null
}

/**
 * A conta do cálculo em português, como alguém escreveria no papel — ex.:
 * “Data de admissão + (ano de hoje − ano de Data de admissão) anos”. `name` dá o nome de cada campo;
 * `param`, o de cada pergunta.
 */
export function explainExpr(expr: Expr, name: (ref: FieldRef) => string, param: (key: string) => string = (key) => key): string {
  const grouped = new Set([...Object.keys(INFIX), ...Object.keys(COMPARE), 'add_years', 'add_months', 'add_days', 'coalesce', 'round', 'and', 'or', 'if', 'is_empty'])
  const simple = (e: Expr) => !('fn' in e) || !grouped.has(e.fn)
  const inner = (e: Expr) => (simple(e) ? text(e) : `(${text(e)})`)
  function text(e: Expr): string {
    if ('field' in e) return name(e.field)
    if ('param' in e) return `resposta de “${param(e.param)}”`
    if ('value' in e) {
      const value = e.value
      if (typeof value === 'number') return value.toLocaleString('pt-BR', { maximumFractionDigits: 6 })
      if (typeof value === 'boolean') return value ? 'Sim' : 'Não'
      return brDate(value) ?? `“${value}”`
    }
    const args = e.args ?? []
    const [a, b] = args
    if (e.fn in INFIX && a && b) return `${inner(a)} ${INFIX[e.fn]} ${inner(b)}`
    if (e.fn in COMPARE && a && b) return `${inner(a)} ${COMPARE[e.fn]} ${inner(b)}`
    if (e.fn === 'and' || e.fn === 'or') return args.map(inner).join(e.fn === 'and' ? ' e ' : ' ou ')
    if (e.fn === 'not' && a) return `não ${inner(a)}`
    if (e.fn === 'if' && a && b && args[2]) return `se ${text(a)}, então ${inner(b)}; senão ${inner(args[2])}`
    if (e.fn === 'is_empty' && a) return `${inner(a)} está vazio`
    if (e.fn === 'abs' && a) return `valor absoluto de ${inner(a)}`
    if ((e.fn === 'left' || e.fn === 'right') && a && b) return `${e.fn === 'left' ? 'primeiras' : 'últimas'} ${inner(b)} letras de ${inner(a)}`
    if (e.fn === 'length' && a) return `quantidade de letras de ${inner(a)}`
    if (e.fn === 'today') return 'hoje'
    if (e.fn in PART_OF && a) return `${PART_OF[e.fn]} de ${inner(a)}`
    if (e.fn === 'add_years' && a && b) {
      const years = 'value' in b && b.value === 1 ? '1 ano' : `${inner(b)} anos`
      return `${inner(a)} + ${years}`
    }
    if (e.fn === 'add_months' && a && b) {
      const months = 'value' in b && b.value === 1 ? '1 mês' : `${inner(b)} meses`
      return `${inner(a)} + ${months}`
    }
    if (e.fn === 'add_days' && a && b) return `${inner(a)} + ${'value' in b && b.value === 1 ? '1 dia' : `${inner(b)} dias`}`
    if (e.fn === 'weekday_name' && a) return `dia da semana de ${inner(a)}`
    if (e.fn === 'month_name' && a) return `nome do mês de ${inner(a)}`
    if (e.fn === 'format_date' && a && b) return `${inner(a)} escrita como “${'value' in b ? String(b.value) : ''}”`
    if ((e.fn === 'first_word' || e.fn === 'last_word') && a) return `${e.fn === 'first_word' ? 'primeira' : 'última'} palavra de ${inner(a)}`
    if ((e.fn === 'text_before' || e.fn === 'text_after') && a && b) return `o que vem ${e.fn === 'text_before' ? 'antes' : 'depois'} de ${inner(b)} em ${inner(a)}`
    if (e.fn === 'remove_accents' && a) return `${inner(a)} sem acentos`
    if (e.fn === 'replace' && a && b && args[2]) return `${inner(a)} trocando ${inner(b)} por ${inner(args[2])}`
    if (e.fn === 'next_anniversary' && a) return `próximo aniversário de ${inner(a)}`
    if (e.fn === 'interval_text' && a && b) {
      return 'fn' in b && b.fn === 'today' ? `tempo desde ${inner(a)} até hoje, por extenso` : `tempo de ${inner(a)} até ${inner(b)}, por extenso`
    }
    if (e.fn in BETWEEN && a && b) {
      return 'fn' in b && b.fn === 'today' ? `${BETWEEN[e.fn]} desde ${inner(a)} até hoje` : `${BETWEEN[e.fn]} de ${inner(a)} até ${inner(b)}`
    }
    if (e.fn === 'round' && a && b) {
      const places = 'value' in b ? Number(b.value) : 0
      return `${inner(a)}, arredondado ${places === 0 ? 'sem casas decimais' : `com ${places} ${places === 1 ? 'casa decimal' : 'casas decimais'}`}`
    }
    if (e.fn === 'coalesce') return args.map(inner).join(' (se vazio: ') + ')'.repeat(Math.max(0, args.length - 1))
    if (e.fn === 'concat') return `juntar ${args.map(inner).join(', ')}`
    if (e.fn === 'upper' && a) return `${inner(a)} em maiúsculas`
    if (e.fn === 'lower' && a) return `${inner(a)} em minúsculas`
    if (e.fn === 'trim' && a) return `${inner(a)} sem espaços nas pontas`
    return `${e.fn}(${args.map(text).join(', ')})`
  }
  return text(expr)
}

// --- Tipo do resultado (as mesmas regras da API) -------------------------------------------------

const NUMBERS: FieldType[] = ['integer', 'decimal']

export function refType(dataset: Dataset, ref: FieldRef, lookup: TableLookup): FieldType | null {
  const table = tableOf(dataset, ref.table)
  const type = table ? lookup(table)?.columns.find((c) => c.name === ref.column)?.logical_type : undefined
  return type && type !== 'binary' && type !== 'other' ? type : null
}

export function exprType(expr: Expr, dataset: Dataset, lookup: TableLookup, params: { key: string; type: FieldType }[]): FieldType | null {
  if ('field' in expr) return refType(dataset, expr.field, lookup)
  if ('param' in expr) return params.find((p) => p.key === expr.param)?.type ?? null
  if ('value' in expr) {
    const value = expr.value
    if (typeof value === 'boolean') return 'boolean'
    if (typeof value === 'number') return Number.isInteger(value) ? 'integer' : 'decimal'
    return /^\d{4}-\d{2}-\d{2}$/.test(value) ? 'date' : 'text'
  }
  const kinds = (expr.args ?? []).map((arg) => exprType(arg, dataset, lookup, params))
  switch (expr.fn) {
    case 'add':
    case 'subtract':
    case 'multiply':
      return kinds.every((k) => k === 'integer') ? 'integer' : 'decimal'
    case 'divide':
    case 'round':
      return 'decimal'
    case 'coalesce':
      return kinds[0] ?? null
    case 'concat':
    case 'interval_text':
    case 'weekday_name':
    case 'month_name':
    case 'format_date':
    case 'first_word':
    case 'last_word':
    case 'text_before':
    case 'text_after':
    case 'remove_accents':
    case 'replace':
    case 'upper':
    case 'lower':
    case 'trim':
      return 'text'
    case 'today':
    case 'add_years':
    case 'add_months':
    case 'add_days':
    case 'next_anniversary':
      return 'date'
    case 'if': {
      const yes = kinds[1] ?? null
      const no = kinds[2] ?? null
      return isNumber(yes) && isNumber(no) && (yes === 'decimal' || no === 'decimal') ? 'decimal' : (yes ?? no)
    }
    case 'abs':
      return kinds[0] ?? null
    case 'left':
    case 'right':
      return 'text'
    default:
      if (CONDITION_FNS.has(expr.fn)) return 'boolean'
      return 'integer' // year, month, day, length, *_between
  }
}

export const isNumber = (type: FieldType | null) => type !== null && NUMBERS.includes(type)
