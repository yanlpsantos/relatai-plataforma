import { describe, expect, it } from 'vitest'

import { type Definition, type Inline, addColumn, mainDataset, newDefinition } from './definition'
import { canRemove, getBlock, insertBlock, moveBlock, newBlock, removeBlock, setPage } from './layout'
import { cleanContent, fromDoc, toDoc, valueGroups } from './text'
import { addTotal } from './table'

function start(): Definition {
  let doc = newDefinition({
    sourceId: 'ds1',
    root: { schema: 'hr', table: 'employees' },
    title: 'Colaboradores',
  })
  doc = addColumn(doc, 1, { path: [], column: 'full_name', label: 'Nome completo', pathLabel: '' }, [])
  return doc
}

const noLookup = () => undefined

describe('blocos da folha', () => {
  it('inclui, move e remove blocos; a tabela não sai', () => {
    const doc = start()
    const inserted = insertBlock(doc, 'header', newBlock(doc, 'paragraph'), null)
    expect(inserted.ref).toEqual({ area: 'header', index: 0 })
    expect(doc.layout.header).toEqual([]) // o original não muda

    const afterTitle = insertBlock(doc, 'body', newBlock(doc, 'paragraph'), 0)
    expect(afterTitle.definition.layout.body.map((b) => b.type)).toEqual(['heading', 'paragraph', 'data_table'])

    const moved = moveBlock(afterTitle.definition, afterTitle.ref, -1)
    expect(moved.ref).toEqual({ area: 'body', index: 0 })
    expect(moved.definition.layout.body.map((b) => b.type)).toEqual(['paragraph', 'heading', 'data_table'])
    // Já no topo: não sai do lugar.
    expect(moveBlock(moved.definition, moved.ref, -1).definition).toBe(moved.definition)

    const table = { area: 'body' as const, index: 2 }
    expect(canRemove(moved.definition, table)).toBe(false)
    expect(removeBlock(moved.definition, table)).toBe(moved.definition)
    expect(removeBlock(moved.definition, moved.ref).layout.body.map((b) => b.type)).toEqual(['heading', 'data_table'])
  })

  it('ficha começa com o primeiro campo e guarda pelo menos um bloco', () => {
    const doc = start()
    const { definition, ref } = insertBlock(doc, 'body', newBlock(doc, 'record_section'), null)
    const section = getBlock(definition, ref)
    expect(section?.type).toBe('record_section')
    const title = getBlock(definition, { ...ref, child: 0 })
    expect(title).toEqual({
      type: 'heading',
      level: 2,
      content: [
        {
          type: 'field',
          dataset: 'dados',
          key: mainDataset(doc).fields[0]?.key,
        },
      ],
    })

    const inside = insertBlock(definition, 'body', newBlock(definition, 'page_break'), 1, ref.index)
    expect(inside.ref).toEqual({ ...ref, child: 2 })
    let current = removeBlock(inside.definition, { ...ref, child: 0 })
    current = removeBlock(current, { ...ref, child: 0 })
    const last = { ...ref, child: 0 }
    expect(canRemove(current, last)).toBe(false)
    expect(getBlock(current, last)?.type).toBe('page_break')
  })

  it('página: orientação e margens', () => {
    const doc = setPage(start(), {
      orientation: 'landscape',
      margins_mm: [10, 10, 10, 10],
    })
    expect(doc.page).toEqual({
      size: 'A4',
      orientation: 'landscape',
      margins_mm: [10, 10, 10, 10],
    })
  })
})

describe('textos com valores', () => {
  const label = () => 'etiqueta'

  it('vai e volta do editor sem perder marcas, quebras e valores', () => {
    const content: Inline[] = [
      { type: 'text', text: 'Emitido em ' },
      { type: 'current_date' },
      { type: 'text', text: '\nTotal: ', marks: ['bold'] },
      { type: 'aggregate', dataset: 'dados', key: 'quantidade' },
    ]
    const doc = toDoc(content, label)
    expect(doc.content?.[0]?.content?.map((n) => n.type)).toEqual(['text', 'value', 'hardBreak', 'text', 'value'])
    expect(fromDoc(doc)).toEqual([
      { type: 'text', text: 'Emitido em ' },
      { type: 'current_date' },
      { type: 'text', text: '\n' },
      { type: 'text', text: 'Total: ', marks: ['bold'] },
      { type: 'aggregate', dataset: 'dados', key: 'quantidade' },
    ])
  })

  it('junta textos vizinhos com as mesmas marcas e descarta texto vazio', () => {
    const doc = {
      type: 'doc',
      content: [
        {
          type: 'paragraph',
          content: [
            { type: 'text', text: 'Olá ', marks: [{ type: 'italic' }] },
            { type: 'text', text: 'mundo', marks: [{ type: 'italic' }] },
          ],
        },
        { type: 'paragraph' },
      ],
    }
    expect(fromDoc(doc)).toEqual([
      { type: 'text', text: 'Olá mundo', marks: ['italic'] },
      { type: 'text', text: '\n' },
    ])
    expect(cleanContent([{ type: 'text', text: '' }, { type: 'current_date' }])).toEqual([{ type: 'current_date' }])
  })

  it('oferece campos só dentro da ficha e só os totais do relatório inteiro', () => {
    let doc = start()
    doc = addTotal(doc, 1, {
      fn: 'count',
      of: null,
      label: 'Quantidade',
      place: 'both',
    })
    doc = addTotal(doc, 1, {
      fn: 'count',
      of: null,
      label: 'Por grupo',
      place: 'both',
    })
    const byGroup = mainDataset(doc).aggregates?.[1]
    if (byGroup) byGroup.scope = 'group' // subtotal só por grupo: não tem um valor único
    const outside = valueGroups(doc, noLookup, false)
    expect(outside.map((g) => g.label)).toEqual(['Geral', 'Totais do relatório'])
    expect(outside[1]?.items.map((i) => i.label)).toEqual(['Quantidade'])
    const inside = valueGroups(doc, noLookup, true)
    expect(inside.map((g) => g.label)).toEqual(['Geral', 'Campos do registro', 'Totais do relatório'])
  })
})
