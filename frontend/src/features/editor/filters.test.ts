import { describe, expect, it } from 'vitest'

import { type Definition, type FieldToAdd, type LinkStep, mainDataset, newDefinition } from './definition'
import {
  type Condition,
  relativeText,
  type FilterGroup,
  addCondition,
  addParameter,
  askAtRun,
  askedConditions,
  fixedView,
  isAsked,
  orderParameters,
  setFixedOp,
  duplicateNode,
  filterProblems,
  isAdvanced,
  mergeOptions,
  moveNode,
  removeNode,
  removeParameter,
  rootFilter,
  setGroupOp,
  setMultiple,
  canBeMultiple,
  setOperator,
  setValue,
  stopAsking,
  updateParameter,
} from './filters'
import { hiddenFeatures } from './hidden'

const DEPARTMENT: LinkStep = { via: ['department_id'], table: { schema: 'hr', table: 'departments' }, name: 'Departamento' }
const field = (column: string, label: string, path: LinkStep[] = []): FieldToAdd => ({ path, column, label, pathLabel: '' })

function start(): Definition {
  return newDefinition({ sourceId: 'ds1', root: { schema: 'hr', table: 'employees' }, title: 'Colaboradores' })
}

const namer = (condition: Condition) =>
  ({ status: { label: 'Situação', type: 'text' }, admission_date: { label: 'Data de admissão', type: 'date' }, name: { label: 'Departamento', type: 'text' } })[
    condition.field?.column ?? ''
  ] as { label: string; type: 'text' | 'date' }

describe('filtros no documento', () => {
  it('monta condições em frases, com junções automáticas e sem deixar sobras', () => {
    let doc = addCondition(start(), [], field('status', 'Situação'), 'text')
    doc = setValue(doc, [0], 'ACTIVE')
    doc = addCondition(doc, [], field('name', 'Departamento', [DEPARTMENT]), 'text')
    doc = setValue(doc, [1], 'Vendas')

    expect(rootFilter(doc)).toEqual({
      type: 'group',
      op: 'and',
      items: [
        { type: 'condition', field: { table: 'root', column: 'status' }, operator: 'equals', value: 'ACTIVE' },
        { type: 'condition', field: { table: 'departamento', column: 'name' }, operator: 'equals', value: 'Vendas' },
      ],
    })
    // Filtrar por um campo que não é coluna cria a junção; tirar o filtro, remove.
    expect(mainDataset(doc).joins?.map((j) => j.key)).toEqual(['departamento'])
    doc = removeNode(doc, [1])
    expect(mainDataset(doc).joins).toEqual([])
    doc = removeNode(doc, [0])
    expect(mainDataset(doc).filter).toBeUndefined() // sem condições, sem filtro
  })

  it('datas começam em “é”, “entre” pede dois valores e confere a ordem', () => {
    let doc = addCondition(start(), [], field('admission_date', 'Data de admissão'), 'date')
    expect(filterProblems(doc, namer)).toEqual(['Complete o filtro “Data de admissão é…”.'])
    doc = setOperator(doc, [0], 'between', 'date', 'Data de admissão')
    doc = setValue(doc, [0], ['2024-12-31', '2024-01-01'])
    expect(filterProblems(doc, namer)).toEqual(['No filtro “Data de admissão”, o valor inicial está depois do final.'])
    doc = setValue(doc, [0], ['2024-01-01', '2024-12-31'])
    expect(filterProblems(doc, namer)).toEqual([])
  })

  it('subgrupo com “qualquer uma”, reordenar e duplicar', () => {
    let doc = addCondition(start(), [], field('status', 'Situação'), 'text')
    doc = addCondition(doc, 'new-group', field('name', 'Departamento', [DEPARTMENT]), 'text')
    doc = addCondition(doc, [1], field('name', 'Departamento', [DEPARTMENT]), 'text')
    const root = rootFilter(doc)
    expect((root.items[1] as FilterGroup).op).toBe('or') // o contrário do grupo principal
    expect((root.items[1] as FilterGroup).items).toHaveLength(2)
    expect(isAdvanced(doc)).toBe(false)

    doc = setGroupOp(doc, [], 'or')
    doc = moveNode(doc, [1], -1)
    expect(rootFilter(doc).items[0]?.type).toBe('group')
    doc = duplicateNode(doc, [1])
    expect(rootFilter(doc).items).toHaveLength(3)
    // O subgrupo some quando fica vazio.
    doc = removeNode(doc, [0, 0])
    doc = removeNode(doc, [0, 0])
    expect(rootFilter(doc).items.every((item) => item.type === 'condition')).toBe(true)
  })

  it('perguntar na hora de rodar cria perguntas opcionais e volta ao valor fixo', () => {
    let doc = addCondition(start(), [], field('admission_date', 'Data de admissão'), 'date')
    doc = setOperator(doc, [0], 'between', 'date', 'Data de admissão')
    doc = askAtRun(doc, [0], 'Data de admissão', 'date')
    expect(rootFilter(doc).items[0]).toMatchObject({ param: ['data_de_admissao_de', 'data_de_admissao_ate'] })
    expect(doc.data.parameters).toEqual([
      { key: 'data_de_admissao_de', label: 'Data de admissão — de', type: 'date', required: false, multiple: false },
      { key: 'data_de_admissao_ate', label: 'Data de admissão — até', type: 'date', required: false, multiple: false },
    ])
    doc = updateParameter(doc, 'data_de_admissao_de', { default: { relative: 'previous_month_start' }, label: 'Admitidos de' })
    expect(doc.data.parameters[0]).toMatchObject({ label: 'Admitidos de', default: { relative: 'previous_month_start' } })
    expect(filterProblems(doc, namer)).toEqual([]) // pergunta em branco: o filtro não se aplica

    // Trocar o operador mantém a pergunta, agora uma só.
    doc = setOperator(doc, [0], 'greater_or_equal', 'date', 'Data de admissão')
    expect(doc.data.parameters.map((p) => p.key)).toEqual(['data_de_admissao'])
    doc = stopAsking(doc, [0])
    expect(doc.data.parameters).toEqual([])
    expect(rootFilter(doc).items[0]).toMatchObject({ value: null })
  })

  it('“é um destes” pergunta vários valores; remover a pergunta volta ao valor fixo', () => {
    let doc = addCondition(start(), [], field('status', 'Situação'), 'text')
    doc = setOperator(doc, [0], 'in_list', 'text', 'Situação')
    doc = askAtRun(doc, [0], 'Situação', 'text')
    expect(doc.data.parameters[0]).toMatchObject({ key: 'situacao', multiple: true })
    doc = removeParameter(doc, 'situacao')
    expect(doc.data.parameters).toEqual([])
    expect(rootFilter(doc).items[0]).toEqual({
      type: 'condition',
      field: { table: 'root', column: 'status' },
      operator: 'in_list',
      value: null,
    })
    expect(filterProblems(doc, namer)).toEqual(['Escolha os valores do filtro “Situação é um destes…”.'])
  })

  it('opções vindas do banco mantêm os nomes já dados', () => {
    expect(
      mergeOptions([{ value: 'ACTIVE', label: 'Ativo' }, { value: 'OLD', label: 'Antigo' }], ['ACTIVE', 'ON_LEAVE']),
    ).toEqual([
      { value: 'ACTIVE', label: 'Ativo' },
      { value: 'ON_LEAVE', label: 'ON_LEAVE' },
    ])
    expect(mergeOptions(null, Array.from({ length: 600 }, (_, i) => i))).toHaveLength(500)
  })

  it('parâmetros de entrada somam (E) com as condições fixas, mesmo com “qualquer uma”', () => {
    let doc = addCondition(start(), [], field('status', 'Situação'), 'text')
    doc = setValue(doc, [0], 'ACTIVE')
    doc = addCondition(doc, [], field('status', 'Situação'), 'text')
    doc = setValue(doc, [1], 'ON_LEAVE')
    doc = setFixedOp(doc, 'or')
    expect(rootFilter(doc).op).toBe('or') // sem parâmetros, o grupo principal mesmo

    // Data vira período (de/até); as condições “qualquer uma” vão para um grupo próprio.
    doc = addParameter(doc, field('admission_date', 'Data de admissão'), 'date', 'Data de admissão')
    const root = rootFilter(doc)
    expect(root.op).toBe('and')
    expect(root.items[0]).toMatchObject({ type: 'group', op: 'or' })
    expect(root.items[1]).toMatchObject({ operator: 'between', param: ['data_de_admissao_de', 'data_de_admissao_ate'] })
    expect(fixedView(doc)).toMatchObject({ op: 'or', path: [0] })
    expect(fixedView(doc).items).toHaveLength(2)
    expect(askedConditions(doc).map((a) => a.path)).toEqual([[1]])

    // Voltar para “todas” desfaz o grupo; tirar o parâmetro devolve o principal às fixas.
    doc = setFixedOp(doc, 'and')
    expect(rootFilter(doc).items.map((i) => i.type)).toEqual(['condition', 'condition', 'condition'])
    doc = setFixedOp(doc, 'or')
    doc = removeNode(doc, [1])
    expect(doc.data.parameters).toEqual([])
    expect(rootFilter(doc)).toMatchObject({ op: 'or', items: [{ value: 'ACTIVE' }, { value: 'ON_LEAVE' }] })
  })

  it('subir e descer condição fixa pula os parâmetros; parâmetros mudam de ordem juntos', () => {
    let doc = addCondition(start(), [], field('status', 'Situação'), 'text')
    doc = addParameter(doc, field('admission_date', 'Data de admissão'), 'date', 'Data de admissão')
    doc = addParameter(doc, field('status', 'Situação'), 'text', 'Situação')
    doc = addCondition(doc, [], field('name', 'Departamento', [DEPARTMENT]), 'text')
    doc = moveNode(doc, [3], -1, isAsked)
    expect(rootFilter(doc).items.map((i) => (isAsked(i) ? 'P' : i.type === 'condition' ? i.field?.column : 'G'))).toEqual(['name', 'status', 'P', 'P'])

    doc = orderParameters(doc, ['situacao', 'data_de_admissao_de', 'data_de_admissao_ate'])
    expect(doc.data.parameters.map((p) => p.key)).toEqual(['situacao', 'data_de_admissao_de', 'data_de_admissao_ate'])
  })

  it('filtro com mais níveis que a tela: só leitura e mantido', () => {
    const doc = start()
    const deep = (column: string) => ({ type: 'condition' as const, field: { table: 'root', column }, operator: 'is_empty' as const })
    mainDataset(doc).filter = {
      type: 'group',
      op: 'and',
      items: [
        deep('email'),
        {
          type: 'group',
          op: 'or',
          items: [deep('cpf'), { type: 'group', op: 'and', items: [deep('status'), { type: 'group', op: 'or', items: [deep('gender')] }] }],
        },
      ],
    }
    expect(isAdvanced(doc)).toBe(true)
    expect(hiddenFeatures(doc)).toEqual(['um filtro avançado'])
  })
})

describe('filtro num cálculo do relatório', () => {
  it('filtra pela chave do cálculo; o cálculo fica no relatório enquanto o filtro usar', () => {
    let doc = start()
    const dataset = mainDataset(doc)
    dataset.calculated = [{ key: 'idade', label: 'Idade', expr: { fn: 'years_between', args: [{ field: { table: 'root', column: 'birth_date' } }, { fn: 'today' }] } }]
    doc = addCondition(doc, [], { calc: 'idade' }, 'integer')
    expect(rootFilter(doc).items).toEqual([{ type: 'condition', calc: 'idade', operator: 'equals', value: null }])
    const named = (condition: Condition) => ({ label: condition.calc === 'idade' ? 'Idade' : '?', type: 'integer' as const })
    expect(filterProblems(doc, named)).toEqual(['Complete o filtro “Idade é igual a…”.'])
    doc = setOperator(doc, [0], 'greater_than', 'integer', 'Idade')
    doc = setValue(doc, [0], 50)
    expect(filterProblems(doc, named)).toEqual([])
    // Perguntado ao rodar: a pergunta leva o nome do cálculo.
    doc = addParameter(doc, { calc: 'idade' }, 'integer', 'Idade')
    expect(doc.data.parameters.map((p) => p.label)).toEqual(['Idade'])
  })
})

describe('data relativa no filtro', () => {
  it('escreve como a tela mostra', () => {
    expect(relativeText({ relative: 'today', days: -90 })).toBe('hoje − 90 dias')
    expect(relativeText({ relative: 'today', days: 1 })).toBe('hoje + 1 dia')
    expect(relativeText({ relative: 'previous_year_start' })).toBe('início do ano passado')
  })
})

describe('vários valores numa pergunta', () => {
  it('liga e desliga em cada filtro, mantendo a pergunta (nome, obrigatória, padrão)', () => {
    let doc = addCondition(start(), [], field('registration_number', 'Matrícula'), 'integer')
    doc = setOperator(doc, [0], 'equals', 'integer', 'Matrícula')
    doc = askAtRun(doc, [0], 'Matrícula', 'integer')
    const [key] = doc.data.parameters.map((p) => p.key)
    doc = updateParameter(doc, key!, { label: 'Matrículas', required: true, default: 1016 })
    const condition = () => rootFilter(doc)!.items[0] as Condition
    expect(canBeMultiple(condition(), 'integer')).toBe(true)

    doc = setMultiple(doc, [0], true)
    expect(condition().operator).toBe('in_list')
    expect(doc.data.parameters).toEqual([
      { key, label: 'Matrículas', type: 'integer', required: true, multiple: true, default: [1016] },
    ])
    doc = setMultiple(doc, [0], false)
    expect(condition().operator).toBe('equals')
    expect(doc.data.parameters[0]).toMatchObject({ key, multiple: false, default: 1016 })

    // Só “é igual a” / “é um destes”, de texto ou número.
    expect(canBeMultiple({ ...condition(), operator: 'greater_than' }, 'integer')).toBe(false)
    expect(canBeMultiple(condition(), 'date')).toBe(false)
  })
})
