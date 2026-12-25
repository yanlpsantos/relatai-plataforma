import type { BlockRef } from './layout'

/** O que está selecionado na folha (as propriedades à direita mostram as opções dele). */
export type Selection =
  | { kind: 'report' }
  | { kind: 'table'; block: number }
  | { kind: 'column'; block: number; key: string }
  | { kind: 'block'; ref: BlockRef }

/** Ids do arrastar e soltar. */
export const columnId = (block: number, key: string) => `col:${block}:${key}`
export const tableEndId = (block: number) => `table-end:${block}`

export const sameRef = (a: BlockRef, b: BlockRef) => a.area === b.area && a.index === b.index && a.child === b.child
