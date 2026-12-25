import type { LogicalType } from './types'

/** Tipo do campo em linguagem simples (o tipo técnico aparece menor, para o TI). */
export const LOGICAL_TYPE_LABELS: Record<LogicalType, string> = {
  text: 'Texto',
  integer: 'Número inteiro',
  decimal: 'Número decimal',
  date: 'Data',
  datetime: 'Data e hora',
  time: 'Hora',
  boolean: 'Sim/Não',
  binary: 'Arquivo',
  other: 'Outro',
}

export function plural(count: number, one: string, many: string): string {
  return `${count.toLocaleString('pt-BR')} ${count === 1 ? one : many}`
}

/** Nome que a pessoa vê: o amigável, ou o técnico quando não há. */
export function shownName(item: { label: string | null; name: string }): string {
  return item.label ?? item.name
}

/** Busca sem diferenciar maiúsculas nem acentos ("funcionario" acha "Funcionário"). */
export function normalize(text: string): string {
  return text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()
}
