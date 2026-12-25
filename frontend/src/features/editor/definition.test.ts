import { renderHook, act } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import {
  type Definition,
  type FieldToAdd,
  type LinkStep,
  addColumn,
  blockingProblem,
  builtOnRoot,
  changeRoot,
  changeSource,
  isColumn,
  joinWords,
  mainDataset,
  makeKey,
  moveColumn,
  newDefinition,
  removeColumn,
  renameColumn,
} from './definition'
import { hiddenFeatures } from './hidden'
import { useHistory } from './history'

const EMPLOYEES = { schema: 'hr', table: 'employees' }
const DEPARTMENT: LinkStep = { via: ['department_id'], table: { schema: 'hr', table: 'departments' }, name: 'Departamento' }
const MANAGER: LinkStep = { via: ['manager_id'], table: EMPLOYEES, name: 'Gestor imediato' }

const field = (column: string, label: string, path: LinkStep[] = []): FieldToAdd => ({
  path,
  column,
  label,
  pathLabel: path.map((s) => s.name).join(' › '),
})

function start(): Definition {
  return newDefinition({ sourceId: 'ds1', root: EMPLOYEES, title: 'Colaboradores' })
}

const TABLE = 1 // posição da tabela em layout.body (depois do título)

function columns(definition: Definition) {
  const block = definition.layout.body[TABLE]
  return block?.type === 'data_table' ? block.columns : []
}

describe('documento do relatório no editor', () => {
  it('cria chaves técnicas válidas e únicas', () => {
    expect(makeKey('Nome do departamento', [])).toBe('nome_do_departamento')
    expect(makeKey('Salário (R$)', [])).toBe('salario_r')
    expect(makeKey('2º turno', [])).toBe('c_2_turno')
    expect(makeKey('Nome', ['nome', 'nome_2'])).toBe('nome_3')
    expect(makeKey('root', [])).toBe('root_1')
    expect(makeKey('x'.repeat(60), ['x'.repeat(40)])).toHaveLength(40)
  })

  it('inclui campos pelas ligações, reaproveitando a junção e desempatando títulos', () => {
    let doc = start()
    doc = addColumn(doc, TABLE, field('full_name', 'Nome completo'), [])
    doc = addColumn(doc, TABLE, field('name', 'Nome do departamento', [DEPARTMENT]), ['Nome completo'])
    doc = addColumn(doc, TABLE, field('code', 'Sigla', [DEPARTMENT]), ['Nome completo', 'Nome do departamento'])
    doc = addColumn(doc, TABLE, field('full_name', 'Nome completo', [MANAGER]), ['Nome completo'], 1)

    const dataset = mainDataset(doc)
    expect(dataset.joins).toEqual([
      { key: 'departamento', source: 'root', via: ['department_id'], table: { schema: 'hr', table: 'departments' } },
      { key: 'gestor_imediato', source: 'root', via: ['manager_id'], table: EMPLOYEES },
    ])
    expect(dataset.fields.map((f) => [f.key, f.ref.table, f.ref.column])).toEqual([
      ['nome_completo', 'root', 'full_name'],
      ['departamento_nome_do_departamento', 'departamento', 'name'],
      ['departamento_sigla', 'departamento', 'code'],
      ['gestor_imediato_nome_completo', 'gestor_imediato', 'full_name'],
    ])
    expect(columns(doc)).toEqual([
      { key: 'nome_completo' },
      { key: 'gestor_imediato_nome_completo', title: 'Nome completo (Gestor imediato)' },
      { key: 'departamento_nome_do_departamento' },
      { key: 'departamento_sigla' },
    ])
    expect(isColumn(doc, TABLE, [MANAGER], 'full_name')).toBe(true)
    expect(isColumn(doc, TABLE, [DEPARTMENT], 'budget')).toBe(false)
    // O mesmo campo duas vezes não vira duas colunas.
    expect(addColumn(doc, TABLE, field('full_name', 'Nome completo'), [])).toBe(doc)
  })

  it('segue ligações em mais de um nível', () => {
    const doc = addColumn(start(), TABLE, field('name', 'Nome do departamento', [MANAGER, DEPARTMENT]), [])
    expect(mainDataset(doc).joins).toEqual([
      { key: 'gestor_imediato', source: 'root', via: ['manager_id'], table: EMPLOYEES },
      { key: 'departamento', source: 'gestor_imediato', via: ['department_id'], table: { schema: 'hr', table: 'departments' } },
    ])
  })

  it('remove a coluna, o campo e as junções que ficaram sem uso', () => {
    let doc = start()
    doc = addColumn(doc, TABLE, field('full_name', 'Nome completo'), [])
    doc = addColumn(doc, TABLE, field('name', 'Nome do departamento', [MANAGER, DEPARTMENT]), [])
    doc = removeColumn(doc, TABLE, 'departamento_nome_do_departamento')
    expect(mainDataset(doc).fields.map((f) => f.key)).toEqual(['nome_completo'])
    expect(mainDataset(doc).joins).toEqual([])
  })

  it('não apaga o que ainda é usado por filtros, totais ou outras partes', () => {
    let doc = start()
    doc = addColumn(doc, TABLE, field('salary', 'Salário'), [])
    doc = addColumn(doc, TABLE, field('name', 'Nome do departamento', [DEPARTMENT]), [])
    const dataset = mainDataset(doc)
    dataset.aggregates = [{ key: 'folha', fn: 'sum', of: 'salario' } as never]
    dataset.filter = {
      type: 'group',
      op: 'and',
      items: [{ type: 'condition', field: { table: 'departamento', column: 'name' }, operator: 'is_not_empty' }],
    }
    doc = removeColumn(doc, TABLE, 'salario')
    doc = removeColumn(doc, TABLE, 'departamento_nome_do_departamento')
    expect(columns(doc)).toEqual([])
    expect(mainDataset(doc).fields.map((f) => f.key)).toEqual(['salario']) // usado no total
    expect(mainDataset(doc).joins?.map((j) => j.key)).toEqual(['departamento']) // usado no filtro
    expect(hiddenFeatures(doc)).toEqual([]) // filtros e totais aparecem no editor
  })

  it('reordena, renomeia e confere o que impede salvar', () => {
    let doc = start()
    expect(blockingProblem(doc)).toBe('Inclua pelo menos um campo na tabela.')
    doc = addColumn(doc, TABLE, field('a', 'A'), [])
    doc = addColumn(doc, TABLE, field('b', 'B'), [])
    expect(blockingProblem(doc)).toBeNull()
    doc = moveColumn(doc, TABLE, 1, 0)
    expect(columns(doc).map((c) => c.key)).toEqual(['b', 'a'])
    doc = renameColumn(doc, TABLE, 'a', '  Coluna   A')
    expect(columns(doc)[1]).toEqual({ key: 'a', title: 'Coluna A' })
    doc = renameColumn(doc, TABLE, 'a', '   ')
    expect(columns(doc)[1]).toEqual({ key: 'a' })
  })

  it('junta palavras em português', () => {
    expect(joinWords(['filtros'])).toBe('filtros')
    expect(joinWords(['filtros', 'totais', 'cálculos'])).toBe('filtros, totais e cálculos')
  })
})

describe('desfazer e refazer', () => {
  it('guarda os passos e junta a digitação num passo só', () => {
    const { result } = renderHook(() => useHistory('a'))
    act(() => result.current.set('b'))
    act(() => result.current.set('bc', 'titulo'))
    act(() => result.current.set('bcd', 'titulo'))
    expect(result.current.value).toBe('bcd')
    act(() => result.current.undo())
    expect(result.current.value).toBe('b')
    act(() => result.current.undo())
    expect(result.current.value).toBe('a')
    expect(result.current.canUndo).toBe(false)
    act(() => result.current.redo())
    act(() => result.current.redo())
    expect(result.current.value).toBe('bcd')
    act(() => result.current.undo())
    act(() => result.current.set('x'))
    expect(result.current.canRedo).toBe(false) // editar depois de desfazer descarta o refazer
  })
})

describe('tabela base', () => {
  it('começa sem; trocar limpa o que dependia dela e mantém textos, perguntas e imagens', () => {
    const blank = newDefinition({ sourceId: 'ds1', title: 'Novo' })
    expect(mainDataset(blank).root).toBeNull()
    expect(blockingProblem(blank)).toBe('Escolha a tabela base (em “Relatório”, à direita).')
    expect(builtOnRoot(blank)).toBe(false)

    const definition = newDefinition({ sourceId: 'ds1', root: { schema: 'hr', table: 'employees' }, title: 'Ativos' })
    const dataset = mainDataset(definition)
    dataset.fields = [{ key: 'nome', ref: { table: 'root', column: 'full_name' } }]
    dataset.aggregates = [{ key: 'quantidade', fn: 'count' }]
    definition.data.parameters = [{ key: 'desde', label: 'Desde', type: 'date' }]
    definition.layout.body[1] = { type: 'data_table', dataset: 'dados', columns: [{ key: 'nome' }], totals: ['quantidade'] }
    definition.layout.header = [
      {
        type: 'paragraph',
        content: [
          { type: 'text', text: 'Total: ' },
          { type: 'aggregate', dataset: 'dados', key: 'quantidade' },
          { type: 'parameter', key: 'desde' },
        ],
      },
      { type: 'image', image_id: 'logo' },
    ]
    expect(builtOnRoot(definition)).toBe(true)

    const next = changeRoot(definition, { schema: 'hr', table: 'departments' })
    expect(mainDataset(next)).toMatchObject({ root: { schema: 'hr', table: 'departments' }, fields: [], aggregates: [], joins: [] })
    expect(next.layout.body[1]).toEqual({ type: 'data_table', dataset: 'dados', columns: [] })
    expect(next.layout.header).toEqual([
      { type: 'paragraph', content: [{ type: 'text', text: 'Total: ' }, { type: 'parameter', key: 'desde' }] },
      { type: 'image', image_id: 'logo' },
    ])
    expect(next.data.parameters).toHaveLength(1)
    expect(mainDataset(definition).fields).toHaveLength(1) // o documento anterior fica intacto (desfazer)

    // Outro banco: a tabela base volta a ficar por escolher.
    const other = changeSource(definition, 'ds2')
    expect(mainDataset(other)).toMatchObject({ source_id: 'ds2', root: null, fields: [], aggregates: [] })
    expect(blockingProblem(other)).toBe('Escolha a tabela base (em “Relatório”, à direita).')
  })
})
