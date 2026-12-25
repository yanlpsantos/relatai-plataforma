import { describe, expect, it } from 'vitest'

import { type Definition, addColumn, mainDataset, newDefinition } from './definition'
import { issueMarks, locateIssue, pathParts } from './issues'
import { insertBlock, newBlock } from './layout'

function start(): Definition {
  let doc = newDefinition({ sourceId: 'ds1', root: { schema: 'hr', table: 'employees' }, title: 'Colaboradores' })
  doc = addColumn(doc, 1, { path: [], column: 'full_name', label: 'Nome completo', pathLabel: '' }, [])
  doc = addColumn(doc, 1, { path: [], column: 'salary', label: 'Salário', pathLabel: '' }, [])
  mainDataset(doc).fields.push({ key: 'fora', ref: { table: 'root', column: 'status' } }) // campo sem coluna
  mainDataset(doc).calculated = [{ key: 'calc', label: 'Cálculo', expr: { fn: 'today', args: [] } }]
  return insertBlock(doc, 'body', newBlock(doc, 'record_section'), null).definition
}

describe('onde fica cada pendência', () => {
  it('lê o caminho da conferência', () => {
    expect(pathParts('data.datasets[0].fields[3].ref.column')).toEqual(['data', 'datasets', 0, 'fields', 3, 'ref', 'column'])
  })

  it('campo na coluna, campo fora da tabela, cálculo, filtros e perguntas', () => {
    const doc = start()
    expect(locateIssue(doc, 'data.datasets[0].fields[1].ref.column')).toEqual({
      kind: 'select',
      selection: { kind: 'column', block: 1, key: 'salario' },
    })
    expect(locateIssue(doc, 'data.datasets[0].fields[2].ref')).toEqual({ kind: 'select', selection: { kind: 'table', block: 1 } })
    expect(locateIssue(doc, 'data.datasets[0].calculated[0].expr')).toEqual({ kind: 'calc', key: 'calc' })
    expect(locateIssue(doc, 'data.datasets[0].filter.items[1].field.column')).toEqual({ kind: 'filters' })
    expect(locateIssue(doc, 'data.parameters[0]')).toEqual({ kind: 'filters' })
    expect(locateIssue(doc, 'data.datasets[0].group_by[0]')).toEqual({ kind: 'select', selection: { kind: 'table', block: 1 } })
    expect(locateIssue(doc, 'data.datasets[1].fields[0]')).toBeNull() // outro conjunto: fora do editor
  })

  it('blocos da folha, inclusive dentro da ficha', () => {
    const doc = start()
    expect(locateIssue(doc, 'layout.body[1].columns[0].format')).toEqual({
      kind: 'select',
      selection: { kind: 'column', block: 1, key: 'nome_completo' },
    })
    expect(locateIssue(doc, 'layout.body[0].content[0]')).toEqual({ kind: 'select', selection: { kind: 'block', ref: { area: 'body', index: 0 } } })
    expect(locateIssue(doc, 'layout.body[2].content[1].content[0]')).toEqual({
      kind: 'select',
      selection: { kind: 'block', ref: { area: 'body', index: 2, child: 1 } },
    })
    expect(locateIssue(doc, 'layout.header[5]')).toBeNull()
    expect(locateIssue(doc, 'page.margins_mm')).toEqual({ kind: 'select', selection: { kind: 'report' } })
  })

  it('marca na folha as colunas, tabelas e blocos com pendência', () => {
    const marks = issueMarks(start(), [
      { path: 'data.datasets[0].fields[0].ref', message: 'a' },
      { path: 'data.datasets[0].sort[0]', message: 'b' },
      { path: 'layout.body[2].content[0]', message: 'c' },
      { path: 'data.datasets[0].filter', message: 'd' },
    ])
    expect([...marks.columns]).toEqual(['1:nome_completo'])
    expect([...marks.tables]).toEqual([1])
    expect([...marks.blocks]).toEqual(['body:2:0'])
  })
})
