/**
 * Respostas às perguntas do relatório: a tela mostra e aceita o formato brasileiro
 * (31/12/2025, 1.234,56) e a API recebe o formato técnico (2025-12-31, 1234.56).
 */

import type { ParameterType, Question, Scalar } from './types'

/** O que está no campo da tela: texto, ou a lista de opções marcadas (pergunta de várias). */
export type Draft = string | string[]

export type Converted = { value: unknown } | { error: string }

const pad = (n: number) => String(n).padStart(2, '0')

function validDate(year: number, month: number, day: number): boolean {
  const date = new Date(Date.UTC(year, month - 1, day))
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day
}

/** "31/12/2025" ou "31122025" → "2025-12-31"; null se não for uma data válida. */
export function parseDate(text: string): string | null {
  const match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text) ?? /^(\d{2})(\d{2})(\d{4})$/.exec(text)
  if (!match) return null
  const [day, month, year] = [Number(match[1]), Number(match[2]), Number(match[3])]
  if (year < 1000 || !validDate(year, month, day)) return null
  return `${year}-${pad(month)}-${pad(day)}`
}

/** "2025-12-31" → "31/12/2025". */
export function formatDate(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  return match ? `${match[3]}/${match[2]}/${match[1]}` : iso
}

function parseTime(text: string): string | null {
  const match = /^(\d{1,2}):(\d{2})$/.exec(text)
  if (!match || Number(match[1]) > 23 || Number(match[2]) > 59) return null
  return `${pad(Number(match[1]))}:${match[2]}`
}

/**
 * Número no formato brasileiro: vírgula nas casas decimais, ponto (opcional) nos milhares.
 * "1.234,56" → "1234.56"; "1.500" → "1500". Devolve null se não der para entender.
 */
export function parseNumber(text: string, integer: boolean): string | null {
  const compact = text.replace(/\s/g, '')
  const match = /^(-?)(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?$/.exec(compact)
  if (!match) return null
  const [, sign = '', whole = '', decimals] = match
  if (integer && decimals !== undefined) return null
  const digits = whole.replace(/\./g, '').replace(/^0+(?=\d)/, '')
  return `${sign}${digits}${decimals !== undefined ? `.${decimals}` : ''}`
}

/** 1234.5 → "1234,5" (sem separador de milhar, para não confundir ao editar). */
function formatNumber(value: Scalar): string {
  return String(value).replace('.', ',')
}

const EXPECTED: Record<ParameterType, string> = {
  text: '',
  integer: 'Informe um número inteiro, por exemplo 1500.',
  decimal: 'Informe um número, por exemplo 1.234,56.',
  date: 'Informe uma data válida no formato DD/MM/AAAA.',
  datetime: 'Informe data e hora no formato DD/MM/AAAA HH:MM.',
  time: 'Informe a hora no formato HH:MM.',
  boolean: 'Escolha Sim ou Não.',
}

/** Texto digitado → valor da API (sem opções fixas). */
function convertOne(type: ParameterType, text: string): Converted {
  let value: unknown = null
  switch (type) {
    case 'text':
      return { value: text }
    case 'integer':
    case 'decimal': {
      const parsed = parseNumber(text, type === 'integer')
      value = parsed === null ? null : type === 'integer' ? Number(parsed) : parsed
      break
    }
    case 'date':
      value = parseDate(text)
      break
    case 'datetime': {
      const [day, time, ...rest] = text.split(/\s+/)
      const date = parseDate(day ?? '')
      const clock = parseTime(time ?? '')
      value = date && clock && rest.length === 0 ? `${date}T${clock}` : null
      break
    }
    case 'time':
      value = parseTime(text)
      break
    case 'boolean':
      value = text === 'true' ? true : text === 'false' ? false : null
      break
  }
  return value === null ? { error: EXPECTED[type] } : { value }
}

/** Valor da API → texto do campo (para mostrar os padrões). */
function displayOne(type: ParameterType, value: Scalar): string {
  if (typeof value === 'boolean') return String(value)
  if (type === 'integer' || type === 'decimal') return formatNumber(value)
  if (type === 'date') return formatDate(String(value))
  if (type === 'datetime') {
    const [date = '', time = ''] = String(value).split('T')
    return `${formatDate(date)} ${time.slice(0, 5)}`.trim()
  }
  if (type === 'time') return String(value).slice(0, 5)
  return String(value)
}

/**
 * Separadores de uma lista digitada: vírgula, ponto e vírgula ou quebra de linha. Em número com
 * casas decimais, a vírgula é das casas (1.234,56): ali só ponto e vírgula e quebra de linha.
 */
const commaSeparates = (type: ParameterType) => type !== 'decimal'

/**
 * “1016, 1017,,2025” → ["1016", "1017", "2025"]: espaços nas pontas e vazios saem; entre aspas,
 * a vírgula faz parte do valor (“"Silva, João", Souza”).
 */
export function splitValues(type: ParameterType, text: string): string[] {
  const separators = commaSeparates(type) ? ',;\n' : ';\n'
  const items: string[] = []
  let current = ''
  let quoted = false
  for (const char of text) {
    if (char === '"') quoted = !quoted
    else if (separators.includes(char) && !quoted) {
      items.push(current.trim())
      current = ''
    } else current += char
  }
  items.push(current.trim())
  return items.filter(Boolean)
}

/** Para comparar nomes: sem acentos, maiúsculas e espaços extras. */
const plain = (text: string) =>
  text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim()

/** Valores → texto do campo, na ordem e sem repetir (o contrário de `splitValues`). */
export function joinValues(type: ParameterType, values: string[]): string {
  const separator = commaSeparates(type) ? ', ' : '; '
  const quote = (value: string) => (commaSeparates(type) && /[,;"]/.test(value) ? `"${value.replace(/"/g, '')}"` : value)
  return [...new Set(values)].map(quote).join(separator)
}

/** Quantos valores (distintos) há no campo de uma pergunta de vários valores. */
export const countValues = (type: ParameterType, text: string): number => new Set(splitValues(type, text)).size

/** Como o campo começa: o padrão da pergunta (já calculado para hoje) ou vazio. */
export function initialDraft(question: Question): Draft {
  const { default: value } = question
  if (question.options) {
    const values = Array.isArray(value) ? value : value === null ? [] : [value]
    const chosen = values.map(String)
    return question.multiple ? joinValues(question.type, chosen) : (chosen[0] ?? '')
  }
  if (question.multiple) {
    return Array.isArray(value) ? joinValues(question.type, value.map((v) => displayOne(question.type, v))) : ''
  }
  return value === null || Array.isArray(value) ? '' : displayOne(question.type, value)
}

function isBlank(draft: Draft): boolean {
  return Array.isArray(draft) ? draft.length === 0 : draft.trim() === ''
}

/**
 * Campo da tela → resposta da API. Em branco: `undefined` (a API aplica o padrão ou avisa que é
 * obrigatória — a mensagem vem de lá, igual para todo mundo).
 */
export function convertDraft(question: Question, draft: Draft): Converted | undefined {
  if (isBlank(draft)) {
    return question.required ? { error: `Informe “${question.label}”.` } : undefined
  }
  if (question.options) {
    // A tela guarda o valor como texto; a API recebe o valor original da opção. Digitado, vale o
    // valor ou o nome da opção (“ACTIVE” ou “Ativo”).
    const byText = new Map(question.options.map((o) => [String(o.value), o.value]))
    const byLabel = new Map(question.options.map((o) => [plain(o.label), o.value]))
    const items = Array.isArray(draft) ? draft : question.multiple ? splitValues(question.type, draft) : [draft.trim()]
    const chosen: (string | number)[] = []
    for (const item of items) {
      const value = byText.get(item) ?? byLabel.get(plain(item))
      if (value === undefined) return { error: question.multiple ? `“${item}” não é uma das opções.` : 'Escolha uma das opções.' }
      if (!chosen.includes(value)) chosen.push(value)
    }
    if (chosen.length === 0) return question.required ? { error: `Informe “${question.label}”.` } : undefined
    return { value: question.multiple ? chosen : chosen[0] }
  }
  if (question.multiple) {
    const items = Array.isArray(draft) ? draft.map((item) => item.trim()).filter(Boolean) : splitValues(question.type, draft)
    if (items.length === 0) return question.required ? { error: `Informe “${question.label}”.` } : undefined
    const values: unknown[] = []
    const seen = new Set<string>()
    for (const item of items) {
      const converted = convertOne(question.type, item)
      if ('error' in converted) return { error: `“${item}”: ${converted.error}` }
      const key = JSON.stringify(converted.value)
      if (seen.has(key)) continue // repetidos saem
      seen.add(key)
      values.push(converted.value)
    }
    return { value: values }
  }
  return convertOne(question.type, (draft as string).trim())
}

/** Todas as respostas; `errors` por chave quando alguma não dá para entender. */
export function collectAnswers(
  questions: Question[],
  drafts: Record<string, Draft>,
): { values: Record<string, unknown>; errors: Record<string, string> } {
  const values: Record<string, unknown> = {}
  const errors: Record<string, string> = {}
  for (const question of questions) {
    const converted = convertDraft(question, drafts[question.key] ?? '')
    if (converted === undefined) continue
    if ('error' in converted) errors[question.key] = converted.error
    else values[question.key] = converted.value
  }
  return { values, errors }
}

const PLACEHOLDERS: Partial<Record<ParameterType, string>> = {
  date: 'DD/MM/AAAA',
  datetime: 'DD/MM/AAAA HH:MM',
  time: 'HH:MM',
}

/** Formato esperado, dentro do campo (datas e horas). */
export function formatPlaceholder(question: Question): string | undefined {
  return question.options || question.multiple ? undefined : PLACEHOLDERS[question.type]
}

/** Dica mostrada embaixo do campo. */
export function formatHint(question: Question): string | undefined {
  // Vários valores: separados por vírgula (dispensa explicação); só os números com casas
  // decimais pedem ponto e vírgula, e isso não dá para adivinhar.
  if (question.multiple) return commaSeparates(question.type) ? undefined : 'Separe os valores por ponto e vírgula, por exemplo 1.234,56; 2.000,00.'
  if (question.options) return undefined
  if (question.type === 'decimal') return 'Use vírgula nas casas decimais, por exemplo 1.234,56.'
  return undefined
}
