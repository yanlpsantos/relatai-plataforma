/**
 * Filtros (“quais registros entram”) e perguntas feitas na hora de rodar, sobre o documento do
 * relatório. Mesmas regras da API (validation.py): operadores por tipo, “entre” com dois valores,
 * pergunta compatível com o campo. Cada função devolve um documento novo.
 */

import { type Definition, type FieldToAdd, type FieldRef, ensureField, mainDataset, makeKey, pruneJoins } from './definition'

export type FieldType = 'text' | 'integer' | 'decimal' | 'date' | 'datetime' | 'time' | 'boolean'
export type Scalar = string | number | boolean

export type Operator =
  | 'equals'
  | 'not_equals'
  | 'greater_than'
  | 'less_than'
  | 'greater_or_equal'
  | 'less_or_equal'
  | 'contains'
  | 'starts_with'
  | 'ends_with'
  | 'is_empty'
  | 'is_not_empty'
  | 'between'
  | 'in_list'

export interface Condition {
  type: 'condition'
  /** O campo — ou `calc`, a chave de um cálculo do relatório (um dos dois). */
  field?: FieldRef
  calc?: string
  operator: Operator
  value?: FilterValue | FilterValue[] | null
  param?: string | string[] | null
}

/** Valor fixo de um filtro: um valor, ou uma data relativa (só em datas). */
export type FilterValue = Scalar | RelativeValue

export interface FilterGroup {
  type: 'group'
  op: 'and' | 'or'
  items: FilterNode[]
}

export type FilterNode = Condition | FilterGroup

export type RelativeKind =
  | 'today'
  | 'month_start'
  | 'month_end'
  | 'previous_month_start'
  | 'previous_month_end'
  | 'year_start'
  | 'year_end'
  | 'previous_year_start'
  | 'previous_year_end'

/** Data que acompanha o dia em que o relatório roda (ex.: hoje − 90 dias). */
export interface RelativeValue {
  relative: RelativeKind
  days?: number
}

export const isRelative = (value: unknown): value is RelativeValue => Boolean(value && typeof value === 'object' && 'relative' in value)

/** O nome de cada data relativa, como a tela mostra. */
export const RELATIVE_LABELS: Record<RelativeKind, string> = {
  today: 'Hoje',
  month_start: 'Início do mês',
  month_end: 'Fim do mês',
  previous_month_start: 'Início do mês anterior',
  previous_month_end: 'Fim do mês anterior',
  year_start: 'Início do ano',
  year_end: 'Fim do ano',
  previous_year_start: 'Início do ano passado',
  previous_year_end: 'Fim do ano passado',
}

/** “hoje − 90 dias”, “início do ano passado”. */
export function relativeText(value: RelativeValue): string {
  const name = RELATIVE_LABELS[value.relative].toLowerCase()
  const days = value.days ?? 0
  if (!days) return name
  return `${name} ${days > 0 ? '+' : '−'} ${Math.abs(days)} ${Math.abs(days) === 1 ? 'dia' : 'dias'}`
}

export interface ParameterOption {
  value: string | number
  label: string
}

export interface Parameter {
  key: string
  label: string
  type: FieldType
  /** A API considera obrigatória quando omitido. */
  required?: boolean
  multiple?: boolean
  default?: RelativeValue | Scalar | Scalar[] | null
  options?: ParameterOption[] | null
}

/** Caminho de um item do filtro: posições a partir do grupo principal ([2] ou [1, 0]). */
export type NodePath = number[]

export const MAX_OPTIONS = 500
const LABEL_MAX = 120

const EMPTY: Operator[] = ['is_empty', 'is_not_empty']
const ORDER: Operator[] = ['equals', 'not_equals', 'greater_than', 'greater_or_equal', 'less_than', 'less_or_equal']

/** Operadores de cada tipo, na ordem em que a tela mostra (os mesmos que a API aceita). */
export const OPERATORS: Record<FieldType, Operator[]> = {
  text: ['equals', 'not_equals', 'contains', 'starts_with', 'ends_with', 'in_list', ...EMPTY],
  integer: [...ORDER, 'between', 'in_list', ...EMPTY],
  decimal: [...ORDER, 'between', 'in_list', ...EMPTY],
  date: ['equals', 'between', 'greater_or_equal', 'less_or_equal', 'greater_than', 'less_than', 'not_equals', ...EMPTY],
  datetime: ['between', 'greater_or_equal', 'less_or_equal', 'greater_than', 'less_than', 'equals', 'not_equals', ...EMPTY],
  time: ['between', 'greater_or_equal', 'less_or_equal', 'greater_than', 'less_than', 'equals', 'not_equals', ...EMPTY],
  boolean: ['equals', ...EMPTY],
}

const LABELS: Record<Operator, string> = {
  equals: 'é igual a',
  not_equals: 'é diferente de',
  greater_than: 'é maior que',
  less_than: 'é menor que',
  greater_or_equal: 'é maior ou igual a',
  less_or_equal: 'é menor ou igual a',
  contains: 'contém',
  starts_with: 'começa com',
  ends_with: 'termina com',
  is_empty: 'está vazio',
  is_not_empty: 'não está vazio',
  between: 'está entre',
  in_list: 'é um destes',
}

/** Datas e horas leem melhor com antes/depois. */
const TIME_LABELS: Partial<Record<Operator, string>> = {
  equals: 'é',
  not_equals: 'não é',
  greater_than: 'é depois de',
  less_than: 'é antes de',
  greater_or_equal: 'é a partir de',
  less_or_equal: 'é até',
}

export function operatorLabel(operator: Operator, type: FieldType): string {
  if (type === 'boolean' && operator === 'equals') return 'é'
  if (type === 'date' || type === 'datetime' || type === 'time') return TIME_LABELS[operator] ?? LABELS[operator]
  return LABELS[operator]
}

/** Quantos valores o operador usa: nenhum, um, dois (entre) ou uma lista. */
export function arity(operator: Operator): 0 | 1 | 2 | 'list' {
  if (EMPTY.includes(operator)) return 0
  if (operator === 'between') return 2
  if (operator === 'in_list') return 'list'
  return 1
}

export const asFieldType = (type: string | null | undefined): FieldType =>
  type && type in OPERATORS ? (type as FieldType) : 'text'

const clone = <T>(value: T): T => structuredClone(value)

// --- Leitura ---------------------------------------------------------------------------------------

export function rootFilter(definition: Definition): FilterGroup {
  const filter = mainDataset(definition).filter as FilterGroup | null | undefined
  return filter ?? { type: 'group', op: 'and', items: [] }
}

function depth(group: FilterGroup): number {
  return 1 + Math.max(0, ...group.items.map((item) => (item.type === 'group' ? depth(item) : 0)))
}

/**
 * Mais níveis do que a tela mostra: só leitura, preservado. A tela vai até três níveis: o grupo
 * principal, o grupo “qualquer uma” das condições fixas (quando há parâmetros) e subgrupos nele.
 */
export function isAdvanced(definition: Definition): boolean {
  return depth(rootFilter(definition)) > 3
}

/** Condição com parâmetro de entrada (o valor é informado por quem roda o relatório). */
export const isAsked = (node: FilterNode): boolean => node.type === 'condition' && paramKeys(node).length > 0

export interface PlacedNode {
  node: FilterNode
  path: NodePath
}

/**
 * As condições fixas como a aba “Condições” mostra. Os parâmetros de entrada ficam no grupo
 * principal e sempre se somam (E) às condições fixas; quando estas valem com “qualquer uma”, ficam
 * num grupo próprio, que a tela mostra como se fosse o principal.
 */
export function fixedView(definition: Definition): { op: 'and' | 'or'; path: NodePath; items: PlacedNode[] } {
  const root = rootFilter(definition)
  const fixed = root.items.map((node, index) => ({ node, path: [index] })).filter((entry) => !isAsked(entry.node))
  const wrapper = fixed.length === 1 && fixed[0]?.node.type === 'group' && root.op === 'and' && root.items.some(isAsked) ? fixed[0] : null
  if (wrapper && wrapper.node.type === 'group') {
    return { op: wrapper.node.op, path: wrapper.path, items: wrapper.node.items.map((node, index) => ({ node, path: [...wrapper.path, index] })) }
  }
  return { op: root.op, path: [], items: fixed }
}

/** As condições com parâmetro de entrada, onde estiverem. */
export function askedConditions(definition: Definition): { condition: Condition; path: NodePath }[] {
  const found: { condition: Condition; path: NodePath }[] = []
  const walk = (group: FilterGroup, path: NodePath) =>
    group.items.forEach((item, index) => {
      if (item.type === 'group') walk(item, [...path, index])
      else if (isAsked(item)) found.push({ condition: item, path: [...path, index] })
    })
  walk(rootFilter(definition), [])
  return found
}

export function nodeAt(root: FilterGroup, path: NodePath): FilterNode | undefined {
  let node: FilterNode | undefined = root
  for (const index of path) node = node?.type === 'group' ? node.items[index] : undefined
  return node
}

export function conditions(group: FilterGroup): Condition[] {
  return group.items.flatMap((item) => (item.type === 'group' ? conditions(item) : [item]))
}

export const paramKeys = (condition: Condition): string[] =>
  condition.param == null ? [] : Array.isArray(condition.param) ? condition.param : [condition.param]

/** A pergunta é usada em algum lugar (filtros, cálculos, textos), fora da lista de perguntas? */
export function paramInUse(definition: Definition, key: string): boolean {
  const walk = (value: unknown): boolean => {
    if (Array.isArray(value)) return value.some(walk)
    if (!value || typeof value !== 'object') return false
    const record = value as Record<string, unknown>
    if (record.param === key || (Array.isArray(record.param) && record.param.includes(key))) return true
    if (record.type === 'parameter' && record.key === key) return true
    return Object.values(record).some(walk)
  }
  return walk(definition.data.datasets) || walk(definition.layout)
}

/** A pergunta aparece nos textos do relatório (não dá para remover pelo filtro). */
export function paramInTexts(definition: Definition, key: string): boolean {
  const walk = (value: unknown): boolean => {
    if (Array.isArray(value)) return value.some(walk)
    if (!value || typeof value !== 'object') return false
    const record = value as Record<string, unknown>
    return (record.type === 'parameter' && record.key === key) || Object.values(record).some(walk)
  }
  return walk(definition.layout)
}

/** Condições que usam a pergunta (para saber de qual campo ela é). */
export function conditionsUsing(definition: Definition, key: string): Condition[] {
  return conditions(rootFilter(definition)).filter((c) => paramKeys(c).includes(key))
}

// --- Escrita --------------------------------------------------------------------------------------

/** Grava o filtro: sem condições, some; subgrupos vazios saem; junções e perguntas sem uso também. */
function commit(next: Definition, root: FilterGroup, dropped: string[] = []): Definition {
  const dataset = mainDataset(next)
  root.items = root.items.filter((item) => item.type !== 'group' || item.items.length > 0)
  // Um grupo sozinho no principal é o próprio principal (ex.: o grupo das condições fixas depois
  // que o último parâmetro saiu).
  for (let only = root.items[0]; root.items.length === 1 && only?.type === 'group'; only = root.items[0]) {
    root.op = only.op
    root.items = only.items
  }
  if (root.items.length > 0) dataset.filter = root
  else delete dataset.filter
  pruneJoins(dataset)
  // Perguntas criadas para condições que saíram (e que nada mais usa).
  next.data.parameters = next.data.parameters.filter((p) => !dropped.includes(p.key) || paramInUse(next, p.key))
  return next
}

function parentOf(root: FilterGroup, path: NodePath): { group: FilterGroup; index: number } {
  const group = nodeAt(root, path.slice(0, -1))
  const index = path.at(-1)
  if (group?.type !== 'group' || index === undefined) throw new Error(`Caminho inválido: ${path.join('.')}`)
  return { group, index }
}

function conditionAt(root: FilterGroup, path: NodePath): Condition {
  const node = nodeAt(root, path)
  if (node?.type !== 'condition') throw new Error(`Não é uma condição: ${path.join('.')}`)
  return node
}

function edit(definition: Definition, fn: (root: FilterGroup, next: Definition) => string[] | void): Definition {
  const next = clone(definition)
  const root = clone(rootFilter(next))
  const dropped = fn(root, next) ?? []
  return commit(next, root, dropped)
}

/** Em que a condição filtra: um campo do catálogo ou um cálculo do relatório (pela chave). */
export type FilterTarget = FieldToAdd | { calc: string }

function targetOf(next: Definition, target: FilterTarget): { field: FieldRef } | { calc: string } {
  if ('calc' in target) return { calc: target.calc }
  return { field: ensureField(mainDataset(next), target.path, target.column) }
}

function startingCondition(target: { field: FieldRef } | { calc: string }, type: FieldType): Condition {
  const operator = OPERATORS[type][0] ?? 'equals'
  return { type: 'condition', ...target, operator, value: type === 'boolean' ? true : null }
}

/** Nova condição num grupo (`[]` = principal) ou num subgrupo novo (`group: 'new'`). */
export function addCondition(
  definition: Definition,
  where: NodePath | 'new-group',
  field: FilterTarget,
  type: FieldType,
): Definition {
  return edit(definition, (root, next) => {
    const condition = startingCondition(targetOf(next, field), type)
    if (where === 'new-group') {
      root.items.push({ type: 'group', op: root.op === 'and' ? 'or' : 'and', items: [condition] })
      return
    }
    const group = nodeAt(root, where)
    if (group?.type === 'group') group.items.push(condition)
  })
}

export function setConditionField(
  definition: Definition,
  path: NodePath,
  field: FilterTarget,
  type: FieldType,
): Definition {
  return edit(definition, (root, next) => {
    const { group, index } = parentOf(root, path)
    const old = conditionAt(root, path)
    group.items[index] = startingCondition(targetOf(next, field), type)
    return paramKeys(old)
  })
}

/** Cria a pergunta e devolve a chave (dentro de uma edição). */
function createParameter(next: Definition, label: string, type: FieldType, multiple: boolean): string {
  const key = makeKey(label, next.data.parameters.map((p) => p.key))
  next.data.parameters.push({ key, label: label.slice(0, LABEL_MAX), type, required: false, multiple })
  return key
}

function askParams(next: Definition, operator: Operator, label: string, type: FieldType): string | string[] | null {
  const kind = arity(operator)
  if (kind === 0) return null
  if (kind === 2) {
    return [createParameter(next, `${label} — de`, type, false), createParameter(next, `${label} — até`, type, false)]
  }
  return createParameter(next, label, type, kind === 'list')
}

export function setOperator(
  definition: Definition,
  path: NodePath,
  operator: Operator,
  type: FieldType,
  fieldLabel: string,
): Definition {
  return edit(definition, (root, next) => {
    const condition = conditionAt(root, path)
    const before = arity(condition.operator)
    const dropped = paramKeys(condition)
    const asking = dropped.length > 0
    condition.operator = operator
    const after = arity(operator)
    delete condition.param
    if (asking && after !== 0) {
      condition.param = askParams(next, operator, fieldLabel, type)
      delete condition.value
    } else if (after === 0) delete condition.value
    else if (before !== after) condition.value = type === 'boolean' ? true : null
    return dropped
  })
}

/**
 * Dá para aceitar vários valores: filtro “é igual a” ou “é um destes” com uma pergunta só, num tipo
 * que tem “é um destes” (texto e números).
 */
export function canBeMultiple(condition: Condition, type: FieldType): boolean {
  return (condition.operator === 'equals' || condition.operator === 'in_list') && typeof condition.param === 'string' && OPERATORS[type].includes('in_list')
}

/**
 * “Vários valores”: a pergunta passa a aceitar uma lista (o filtro vira “é um destes”) ou volta a
 * um valor só (“é igual a”). A pergunta continua a mesma: nome, obrigatória e opções.
 */
export function setMultiple(definition: Definition, path: NodePath, on: boolean): Definition {
  return edit(definition, (root, next) => {
    const condition = conditionAt(root, path)
    const parameter = next.data.parameters.find((p) => p.key === condition.param)
    if (typeof condition.param !== 'string' || !parameter) return
    condition.operator = on ? 'in_list' : 'equals'
    parameter.multiple = on
    const current = parameter.default
    if (current === undefined || current === null) return
    if (on && !Array.isArray(current)) {
      if (isRelative(current)) delete parameter.default
      else parameter.default = [current]
    } else if (!on && Array.isArray(current)) {
      if (current[0] === undefined) delete parameter.default
      else parameter.default = current[0]
    }
  })
}

export function setValue(definition: Definition, path: NodePath, value: FilterValue | FilterValue[] | null): Definition {
  return edit(definition, (root) => {
    conditionAt(root, path).value = value
  })
}

/** “Perguntar na hora de rodar”: o valor fixo vira pergunta(s) com o nome do campo. */
export function askAtRun(definition: Definition, path: NodePath, fieldLabel: string, type: FieldType): Definition {
  return edit(definition, (root, next) => {
    const condition = conditionAt(root, path)
    const param = askParams(next, condition.operator, fieldLabel, type)
    if (param === null) return
    condition.param = param
    delete condition.value
  })
}

/** Volta a usar um valor fixo (a pergunta sai, se nada mais a usa). */
export function stopAsking(definition: Definition, path: NodePath): Definition {
  return edit(definition, (root) => {
    const condition = conditionAt(root, path)
    const dropped = paramKeys(condition)
    delete condition.param
    condition.value = null
    return dropped
  })
}

export function removeNode(definition: Definition, path: NodePath): Definition {
  return edit(definition, (root) => {
    const { group, index } = parentOf(root, path)
    const [removed] = group.items.splice(index, 1)
    if (!removed) return
    return removed.type === 'group' ? conditions(removed).flatMap(paramKeys) : paramKeys(removed)
  })
}

export function duplicateNode(definition: Definition, path: NodePath): Definition {
  return edit(definition, (root) => {
    const { group, index } = parentOf(root, path)
    const node = group.items[index]
    if (node) group.items.splice(index + 1, 0, clone(node))
  })
}

/** Sobe/desce entre os vizinhos; `skip` pula os que a tela não mostra ali (os parâmetros). */
export function moveNode(definition: Definition, path: NodePath, delta: -1 | 1, skip?: (node: FilterNode) => boolean): Definition {
  return edit(definition, (root) => {
    const { group, index } = parentOf(root, path)
    let target = index + delta
    while (skip && target >= 0 && target < group.items.length && skip(group.items[target] as FilterNode)) target += delta
    if (target < 0 || target >= group.items.length) return
    const [node] = group.items.splice(index, 1)
    if (node) group.items.splice(target, 0, node)
  })
}

export function setGroupOp(definition: Definition, path: NodePath, op: 'and' | 'or'): Definition {
  return edit(definition, (root) => {
    const group = nodeAt(root, path)
    if (group?.type === 'group') group.op = op
  })
}

/**
 * “Todas” / “qualquer uma” das condições fixas. Com parâmetros de entrada, “qualquer uma” vai para
 * um grupo próprio: os parâmetros continuam somando (E) com o resultado.
 */
export function setFixedOp(definition: Definition, op: 'and' | 'or'): Definition {
  return edit(definition, (root) => {
    const asked = root.items.filter(isAsked)
    const fixed = root.items.filter((item) => !isAsked(item))
    if (asked.length === 0) {
      root.op = op
      return
    }
    const wrapper = root.op === 'and' && fixed.length === 1 && fixed[0]?.type === 'group' ? fixed[0] : null
    if (wrapper) {
      if (op === 'and') root.items = [...wrapper.items, ...asked]
      else wrapper.op = op
    } else if (op === 'or') {
      root.op = 'and'
      root.items = [{ type: 'group', op: 'or', items: fixed }, ...asked]
    } else root.op = 'and'
  })
}

function askedOperator(type: FieldType): Operator {
  // Datas: um período (de/até) é o mais pedido.
  return type === 'date' || type === 'datetime' ? 'between' : (OPERATORS[type][0] ?? 'equals')
}

function askedCondition(next: Definition, field: FilterTarget, type: FieldType, label: string): Condition {
  const operator = askedOperator(type)
  return { type: 'condition', ...targetOf(next, field), operator, param: askParams(next, operator, label, type) }
}

/** Novo parâmetro de entrada: uma condição no campo cujo valor é informado na hora de rodar. */
export function addParameter(definition: Definition, field: FilterTarget, type: FieldType, label: string): Definition {
  return edit(definition, (root, next) => {
    // Parâmetros somam (E) com o resto: condições com “qualquer uma” vão para um grupo próprio.
    if (root.op === 'or' && root.items.length > 0) {
      root.items = [{ type: 'group', op: 'or', items: root.items }]
      root.op = 'and'
    }
    root.items.push(askedCondition(next, field, type, label))
  })
}

/** Troca o campo de um parâmetro de entrada (as perguntas são recriadas com o nome do campo). */
export function setParameterField(definition: Definition, path: NodePath, field: FilterTarget, type: FieldType, label: string): Definition {
  return edit(definition, (root, next) => {
    const { group, index } = parentOf(root, path)
    const old = conditionAt(root, path)
    group.items[index] = askedCondition(next, field, type, label)
    return paramKeys(old)
  })
}

/** Põe as perguntas na ordem dada (é a ordem da tela de entrada); as que faltarem vão ao fim. */
export function orderParameters(definition: Definition, keys: string[]): Definition {
  const next = clone(definition)
  const rank = (key: string) => {
    const position = keys.indexOf(key)
    return position < 0 ? keys.length : position
  }
  next.data.parameters = next.data.parameters
    .map((parameter, index) => ({ parameter, index }))
    .sort((a, b) => rank(a.parameter.key) - rank(b.parameter.key) || a.index - b.index)
    .map(({ parameter }) => parameter)
  return next
}

// --- Perguntas -----------------------------------------------------------------------------------

export function updateParameter(definition: Definition, key: string, patch: Partial<Omit<Parameter, 'key' | 'type'>>): Definition {
  const next = clone(definition)
  const parameter = next.data.parameters.find((p) => p.key === key)
  if (!parameter) return definition
  Object.assign(parameter, patch)
  for (const [name, value] of Object.entries(patch)) {
    if (value === undefined || value === null) delete (parameter as unknown as Record<string, unknown>)[name]
  }
  if (parameter.label !== undefined) parameter.label = parameter.label.replace(/\s+/g, ' ').trimStart().slice(0, LABEL_MAX)
  return next
}

export function moveParameter(definition: Definition, key: string, delta: -1 | 1): Definition {
  const index = definition.data.parameters.findIndex((p) => p.key === key)
  const target = index + delta
  if (index < 0 || target < 0 || target >= definition.data.parameters.length) return definition
  const next = clone(definition)
  const [parameter] = next.data.parameters.splice(index, 1)
  if (parameter) next.data.parameters.splice(target, 0, parameter)
  return next
}

/** Remove a pergunta: os filtros que a usavam voltam a pedir um valor fixo. */
export function removeParameter(definition: Definition, key: string): Definition {
  return edit(definition, (root, next) => {
    next.data.parameters = next.data.parameters.filter((p) => p.key !== key)
    for (const condition of conditions(root)) {
      if (paramKeys(condition).includes(key)) {
        delete condition.param
        condition.value = null
      }
    }
  })
}

/**
 * Opções vindas do banco: os valores de agora, mantendo o nome já dado a cada valor que continua
 * existindo (“ACTIVE” → “Ativo”).
 */
export function mergeOptions(current: ParameterOption[] | null | undefined, values: (string | number)[]): ParameterOption[] {
  const named = new Map((current ?? []).map((o) => [String(o.value), o.label]))
  return values.slice(0, MAX_OPTIONS).map((value) => ({
    value,
    label: (named.get(String(value)) ?? String(value)).slice(0, LABEL_MAX) || String(value),
  }))
}

// --- Conferência antes de salvar/pré-visualizar ----------------------------------------------------

/** O nome e o tipo do que a condição filtra (campo ou cálculo). */
export type FieldNamer = (condition: Condition) => { label: string; type: FieldType }

const blank = (value: unknown) => value === null || value === undefined || value === ''

/** Problemas dos filtros e perguntas que impedem salvar (a API confere o resto). */
export function filterProblems(definition: Definition, name: FieldNamer): string[] {
  const problems: string[] = []
  if (!isAdvanced(definition)) {
    for (const condition of conditions(rootFilter(definition))) {
      if (paramKeys(condition).length > 0) continue
      const { label, type } = name(condition)
      const kind = arity(condition.operator)
      const value = condition.value
      const what = `${label} ${operatorLabel(condition.operator, type)}`
      if (kind === 1 && blank(value)) problems.push(`Complete o filtro “${what}…”.`)
      if (kind === 'list' && (!Array.isArray(value) || value.length === 0)) problems.push(`Escolha os valores do filtro “${what}…”.`)
      if (kind === 2) {
        const [first, last] = Array.isArray(value) ? value : []
        if (blank(first) || blank(last)) problems.push(`Complete o filtro “${what}…” com o valor inicial e o final.`)
        else if (first !== undefined && last !== undefined && !isRelative(first) && !isRelative(last) && first > last) {
          problems.push(`No filtro “${label}”, o valor inicial está depois do final.`)
        }
      }
    }
  }
  for (const parameter of definition.data.parameters) {
    if (!parameter.label.trim()) problems.push('Dê um nome a todas as perguntas.')
    if (parameter.options) {
      if (parameter.options.length === 0) problems.push(`A pergunta “${parameter.label}” precisa de pelo menos uma opção.`)
      const values = parameter.options.map((o) => String(o.value))
      if (new Set(values).size !== values.length) problems.push(`A pergunta “${parameter.label}” tem opções repetidas.`)
      if (parameter.options.some((o) => blank(o.value) || !o.label.trim())) {
        problems.push(`Complete o valor e o nome de todas as opções de “${parameter.label}”.`)
      }
    }
  }
  return [...new Set(problems)]
}
