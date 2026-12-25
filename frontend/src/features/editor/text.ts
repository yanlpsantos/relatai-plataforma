/**
 * Texto do relatório (lista de pedaços: texto com negrito/itálico/sublinhado e valores) ↔ documento
 * do Tiptap (um parágrafo com texto, quebras de linha e “etiquetas” de valor).
 */

import type { JSONContent } from '@tiptap/react'

import { type Definition, type Inline, type Mark, mainDataset } from './definition'
import { aggregateLabel, type TableLookup } from './resolve'
import { outputInfo } from './outputs'

const MARKS: Mark[] = ['bold', 'italic', 'underline']
const TEXT_MAX = 5000

export type ValueInline = Exclude<Inline, { type: 'text' }>

/** Nome que a etiqueta mostra na folha de desenho. */
export function valueLabel(definition: Definition, inline: ValueInline, lookup: TableLookup): string {
  switch (inline.type) {
    case 'current_date':
      return inline.format === 'datetime' ? 'data e hora de emissão' : 'data de emissão'
    case 'parameter':
      return definition.data.parameters.find((p) => p.key === inline.key)?.label ?? inline.key
    case 'aggregate':
      return aggregateLabel(mainDataset(definition), inline.key)
    case 'field':
      return outputInfo(definition, inline.key, lookup)?.label ?? inline.key
  }
}

export function toDoc(content: Inline[], label: (inline: ValueInline) => string): JSONContent {
  const nodes: JSONContent[] = []
  for (const inline of content) {
    if (inline.type !== 'text') {
      nodes.push({ type: 'value', attrs: { value: JSON.stringify(inline), label: label(inline) } })
      continue
    }
    const marks = (inline.marks ?? []).map((type) => ({ type }))
    inline.text.split('\n').forEach((part, index) => {
      if (index > 0) nodes.push({ type: 'hardBreak' })
      if (part) nodes.push({ type: 'text', text: part, ...(marks.length ? { marks } : {}) })
    })
  }
  return { type: 'doc', content: [{ type: 'paragraph', ...(nodes.length ? { content: nodes } : {}) }] }
}

/** Documento do Tiptap → pedaços do relatório (textos vizinhos com as mesmas marcas se juntam). */
export function fromDoc(doc: JSONContent): Inline[] {
  const out: Inline[] = []
  const pushText = (text: string, marks: Mark[]) => {
    const last = out.at(-1)
    if (last?.type === 'text' && JSON.stringify(last.marks ?? []) === JSON.stringify(marks)) {
      last.text = (last.text + text).slice(0, TEXT_MAX)
    } else {
      out.push(marks.length ? { type: 'text', text, marks } : { type: 'text', text })
    }
  }
  const paragraphs = doc.content ?? []
  paragraphs.forEach((paragraph, index) => {
    if (index > 0) pushText('\n', [])
    for (const node of paragraph.content ?? []) {
      if (node.type === 'text' && node.text) {
        const marks = MARKS.filter((mark) => node.marks?.some((m) => m.type === mark))
        pushText(node.text, marks)
      } else if (node.type === 'hardBreak') pushText('\n', [])
      else if (node.type === 'value' && typeof node.attrs?.value === 'string') {
        out.push(JSON.parse(node.attrs.value) as Inline)
      }
    }
  })
  return out
}

/** Texto só de espaços não vale (a API recusa texto vazio). */
export function cleanContent(content: Inline[]): Inline[] {
  return content.filter((inline) => inline.type !== 'text' || inline.text.length > 0)
}

export interface ValueGroup {
  label: string
  items: { label: string; inline: ValueInline }[]
}

/** O que dá para pôr no meio de um texto: campos do registro só dentro de uma ficha. */
export function valueGroups(definition: Definition, lookup: TableLookup, inSection: boolean): ValueGroup[] {
  const dataset = mainDataset(definition)
  const groups: ValueGroup[] = [
    {
      label: 'Geral',
      items: [
        { label: 'Data de emissão', inline: { type: 'current_date' } },
        { label: 'Data e hora de emissão', inline: { type: 'current_date', format: 'datetime' } },
      ],
    },
  ]
  if (inSection) {
    const keys = [...dataset.fields.map((f) => f.key), ...(dataset.calculated ?? []).map((c) => c.key)]
    groups.push({
      label: 'Campos do registro',
      items: keys.map((key) => ({
        label: outputInfo(definition, key, lookup)?.label ?? key,
        inline: { type: 'field', dataset: dataset.key, key },
      })),
    })
  }
  const answers = definition.data.parameters.map((p) => ({ label: p.label, inline: { type: 'parameter' as const, key: p.key } }))
  if (answers.length) groups.push({ label: 'Respostas às perguntas', items: answers })
  // Totais do relatório inteiro (os só por grupo não têm um valor único).
  const totals = (dataset.aggregates ?? [])
    .filter((a) => a.scope !== 'group')
    .map((a) => ({ label: aggregateLabel(dataset, a.key), inline: { type: 'aggregate' as const, dataset: dataset.key, key: a.key } }))
  if (totals.length) groups.push({ label: 'Totais do relatório', items: totals })
  return groups
}
