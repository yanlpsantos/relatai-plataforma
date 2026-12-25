import { describe, expect, it } from 'vitest'

import { canChart, chartValues, prepareChart } from './charts'
import { buildExpr, explainExpr, exprType, recognize, type CalcSpec, type Expr } from './calculations'
import { type DataTableBlock, type Definition, type LinkStep, addColumn, ensureField, mainDataset, newDefinition, removeColumn } from './definition'
import {
  addCalculated,
  addGroupLevel,
  addSort,
  addGroupCondition,
  addShare,
  addSummaryTable,
  addTotal,
  canPivot,
  canSummarize,
  hasSummaryTable,
  setBar,
  setPivot,
  removeGroupLevel,
  removeSort,
  removeTotal,
  reorderSort,
  setGroupOrder,
  setHighlights,
  setPagePerGroup,
  setSummary,
  setTop,
  shareTotals,
  setColumnFormat,
  setSortDir,
  setTotalPlace,
  updateCalculated,
  updateGroupCondition,
  updateTotal,
} from './table'
import { insertBlock } from './layout'

const DEPARTMENT: LinkStep = { via: ['department_id'], table: { schema: 'hr', table: 'departments' }, name: 'Departamento' }
const TABLE = 1

function start(): Definition {
  let doc = newDefinition({ sourceId: 'ds1', root: { schema: 'hr', table: 'employees' }, title: 'Colaboradores' })
  doc = addColumn(doc, TABLE, { path: [], column: 'full_name', label: 'Nome completo', pathLabel: '' }, [])
  doc = addColumn(doc, TABLE, { path: [], column: 'salary', label: 'Salário', pathLabel: '' }, [])
  return doc
}

const table = (doc: Definition) => doc.layout.body[TABLE] as DataTableBlock

describe('agrupar, ordenar e totais', () => {
  it('agrupa por um campo fora da tabela e, sem grupos, os subtotais viram totais', () => {
    let doc = addGroupLevel(start(), { path: [DEPARTMENT], column: 'name', label: 'Nome do departamento' })
    const dataset = mainDataset(doc)
    expect(dataset.group_by).toEqual(['departamento_nome_do_departamento'])
    expect(dataset.fields.map((f) => f.key)).toContain('departamento_nome_do_departamento') // campo sem coluna
    expect(table(doc).columns.map((c) => c.key)).toEqual(['nome_completo', 'salario'])

    doc = addTotal(doc, TABLE, { fn: 'count', of: null, label: 'Quantidade', place: 'both' })
    doc = addTotal(doc, TABLE, { fn: 'sum', of: 'salario', label: 'Folha', place: 'group', format: 'currency_brl' })
    expect(mainDataset(doc).aggregates).toEqual([
      { key: 'quantidade', fn: 'count', scope: 'both', label: 'Quantidade' },
      { key: 'folha', fn: 'sum', of: 'salario', scope: 'group', label: 'Folha', format: 'currency_brl' },
    ])
    expect(table(doc).totals).toEqual(['quantidade'])
    expect(table(doc).group_subtotals).toEqual(['quantidade', 'folha'])

    doc = removeGroupLevel(doc, 0)
    expect(mainDataset(doc).group_by).toBeUndefined()
    expect(mainDataset(doc).aggregates?.map((a) => a.scope)).toEqual(['report', 'report'])
    expect(table(doc).totals).toEqual(['quantidade', 'folha'])
    expect(table(doc).group_subtotals).toBeUndefined()
    // O campo e a junção do agrupamento saem junto.
    expect(mainDataset(doc).joins).toEqual([])
    expect(mainDataset(doc).fields.map((f) => f.key)).toEqual(['nome_completo', 'salario'])
  })

  it('total por grupo usado num texto continua valendo para o relatório', () => {
    let doc = addGroupLevel(start(), { key: 'nome_completo' })
    doc = addTotal(doc, TABLE, { fn: 'count', of: null, label: 'Quantidade', place: 'report' })
    doc.layout.body.unshift({ type: 'paragraph', content: [{ type: 'aggregate', dataset: 'dados', key: 'quantidade' }] })
    doc = setTotalPlace(doc, TABLE + 1, 'quantidade', 'group')
    expect(mainDataset(doc).aggregates?.[0]?.scope).toBe('both')
    // Tirar da tabela não apaga: o texto ainda usa.
    doc = removeTotal(doc, TABLE + 1, 'quantidade')
    expect(mainDataset(doc).aggregates?.map((a) => a.key)).toEqual(['quantidade'])
  })

  it('ordenação em hierarquia: arrastar muda quem vem primeiro', () => {
    let doc = addSort(start(), { path: [DEPARTMENT], column: 'company_id', label: 'Empresa' })
    doc = addSort(doc, { key: 'nome_completo' })
    doc = addSort(doc, { key: 'salario' })
    doc = setSortDir(doc, 2, 'desc')
    expect(mainDataset(doc).sort?.map((s) => s.key)).toEqual(['departamento_empresa', 'nome_completo', 'salario'])
    // Salário passa a ser o 1º critério; os outros desempatam, na mesma ordem.
    doc = reorderSort(doc, 2, 0)
    expect(mainDataset(doc).sort).toEqual([
      { key: 'salario', dir: 'desc' },
      { key: 'departamento_empresa', dir: 'asc' },
      { key: 'nome_completo', dir: 'asc' },
    ])
    expect(reorderSort(doc, 0, 9)).toBe(doc) // fora da lista: nada muda
  })

  it('tirar o total apaga o campo que só ele usava', () => {
    let doc = addSort(start(), { path: [DEPARTMENT], column: 'budget', label: 'Orçamento' })
    doc = addTotal(doc, TABLE, { fn: 'sum', of: 'departamento_orcamento', label: 'Orçamentos', place: 'report' })
    doc = removeSort(doc, 0)
    expect(mainDataset(doc).fields.map((f) => f.key)).toContain('departamento_orcamento') // ainda no total
    doc = removeTotal(doc, TABLE, 'orcamentos')
    expect(mainDataset(doc).fields.map((f) => f.key)).toEqual(['nome_completo', 'salario'])
    expect(mainDataset(doc).joins).toEqual([])
  })

  it('ordena, troca a direção e muda o tipo de total', () => {
    let doc = addSort(start(), { key: 'salario' })
    doc = setSortDir(doc, 0, 'desc')
    expect(mainDataset(doc).sort).toEqual([{ key: 'salario', dir: 'desc' }])
    expect(addSort(doc, { key: 'salario' })).toBe(doc) // não repete
    doc = addTotal(doc, TABLE, { fn: 'sum', of: 'salario', label: 'Folha', place: 'report' })
    doc = updateTotal(doc, 'folha', { fn: 'count', label: 'Quantidade' })
    expect(mainDataset(doc).aggregates?.[0]).toEqual({ key: 'folha', fn: 'count', scope: 'report', label: 'Quantidade' })
  })

  it('formato da coluna', () => {
    let doc = setColumnFormat(start(), TABLE, 'salario', 'currency_brl')
    expect(table(doc).columns[1]).toEqual({ key: 'salario', format: 'currency_brl' })
    doc = setColumnFormat(doc, TABLE, 'salario', null)
    expect(table(doc).columns[1]).toEqual({ key: 'salario' })
  })
})

describe('cálculos guiados', () => {
  const admission = { table: 'root', column: 'admission_date' }
  const specs: CalcSpec[] = [
    { template: 'elapsed', from: admission, unit: 'years' },
    { template: 'date_diff', start: admission, end: { table: 'root', column: 'termination_date' }, unit: 'days' },
    { template: 'date_part', of: admission, part: 'month' },
    { template: 'concat', parts: [{ table: 'root', column: 'first' }, { table: 'root', column: 'last' }], separator: ' ' },
    { template: 'math', left: { field: { table: 'root', column: 'salary' } }, op: 'multiply', right: { value: 12 }, decimals: null },
    { template: 'math', left: { field: { table: 'root', column: 'bonus' } }, op: 'divide', right: { field: { table: 'root', column: 'salary' } }, decimals: 2 },
  ]

  it('monta a expressão fechada e reconhece de volta', () => {
    expect(buildExpr(specs[0]!)).toEqual({ fn: 'years_between', args: [{ field: admission }, { fn: 'today', args: [] }] })
    expect(buildExpr(specs[3]!)).toEqual({
      fn: 'concat',
      args: [{ field: { table: 'root', column: 'first' } }, { value: ' ' }, { field: { table: 'root', column: 'last' } }],
    })
    expect(buildExpr(specs[5]!)).toMatchObject({ fn: 'round', args: [{ fn: 'divide' }, { value: 2 }] })
    for (const spec of specs) expect(recognize(buildExpr(spec))).toEqual(spec)
    // Feito fora do editor: não é editado aqui.
    expect(recognize({ fn: 'upper', args: [{ field: admission }] })).toBeNull()
  })

  it('aniversário de uma data (como o Copilot monta) e o dia de uma data', () => {
    const thisYear: CalcSpec = { template: 'anniversary', of: admission, when: 'this_year' }
    const next: CalcSpec = { template: 'anniversary', of: admission, when: 'next' }
    expect(buildExpr(next)).toEqual({
      fn: 'add_years',
      args: [{ field: admission }, { fn: 'add', args: [{ fn: 'years_between', args: [{ field: admission }, { fn: 'today', args: [] }] }, { value: 1 }] }],
    })
    for (const spec of [thisYear, next, { template: 'date_part', of: admission, part: 'day' } as CalcSpec]) {
      expect(recognize(buildExpr(spec))).toEqual(spec)
    }
    // Como a API grava a fórmula do Copilot: `today` sem `args`.
    const fromCopilot = {
      fn: 'add_years',
      args: [{ field: admission }, { fn: 'subtract', args: [{ fn: 'year', args: [{ fn: 'today' }] }, { fn: 'year', args: [{ field: admission }] }] }],
    }
    expect(recognize(fromCopilot)).toEqual(thisYear)
    // Outra conta com add_years: fica só leitura.
    expect(recognize({ fn: 'add_years', args: [{ field: admission }, { value: 5 }] })).toBeNull()
    expect(exprType(buildExpr(thisYear), mainDataset(start()), () => undefined, [])).toBe('date')
  })

  it('mostra a conta em português (a mesma do resumo do Copilot)', () => {
    const name = (ref: { column: string }) => ({ admission_date: 'Data de admissão', salary: 'Salário' })[ref.column] ?? ref.column
    expect(explainExpr(buildExpr({ template: 'anniversary', of: admission, when: 'this_year' }), name)).toBe(
      'Data de admissão + (ano de hoje − ano de Data de admissão) anos',
    )
    expect(explainExpr(buildExpr({ template: 'anniversary', of: admission, when: 'next' }), name)).toBe(
      'Data de admissão + (anos completos desde Data de admissão até hoje + 1) anos',
    )
    expect(explainExpr(buildExpr(specs[0]!), name)).toBe('anos completos desde Data de admissão até hoje')
    expect(explainExpr(buildExpr(specs[5]!), name)).toBe('(bonus ÷ Salário), arredondado com 2 casas decimais')
    expect(explainExpr({ fn: 'multiply', args: [{ field: { table: 'root', column: 'salary' } }, { value: 1.5 }] }, name)).toBe('Salário × 1,5')
    expect(explainExpr({ fn: 'months_between', args: [{ field: admission }, { value: '2030-01-31' }] }, name)).toBe(
      'meses completos de Data de admissão até 31/01/2030',
    )
    const birthday: Expr = { fn: 'interval_text', args: [{ fn: 'today' }, { fn: 'next_anniversary', args: [{ field: admission }] }] }
    expect(explainExpr(birthday, name)).toBe('tempo de hoje até próximo aniversário de Data de admissão, por extenso')
    expect(exprType(birthday, mainDataset(start()), () => undefined, [])).toBe('text')
    expect(explainExpr({ fn: 'add_months', args: [{ field: admission }, { value: 1 }] }, name)).toBe('Data de admissão + 1 mês')
  })

  it('tipo do resultado, como a API', () => {
    const dataset = mainDataset(start())
    const lookup = () => undefined
    const type = (spec: CalcSpec) => exprType(buildExpr(spec), dataset, lookup, [])
    expect(specs.map(type)).toEqual(['integer', 'integer', 'integer', 'text', 'decimal', 'decimal'])
  })

  it('cria como coluna, com as junções do campo escolhido, e some ao remover a coluna', () => {
    let doc = addCalculated(start(), TABLE, 'Anos no departamento', (dataset) => ({
      template: 'elapsed',
      from: ensureField(dataset, [DEPARTMENT], 'created_at'),
      unit: 'years',
    }))
    expect(mainDataset(doc).joins?.map((j) => j.key)).toEqual(['departamento'])
    expect(mainDataset(doc).calculated).toEqual([
      {
        key: 'anos_no_departamento',
        label: 'Anos no departamento',
        expr: { fn: 'years_between', args: [{ field: { table: 'departamento', column: 'created_at' } }, { fn: 'today', args: [] }] },
      },
    ])
    expect(table(doc).columns.map((c) => c.key)).toEqual(['nome_completo', 'salario', 'anos_no_departamento'])

    doc = updateCalculated(doc, 'anos_no_departamento', 'Anos de casa', () => ({ template: 'elapsed', from: admission, unit: 'years' }))
    expect(mainDataset(doc).joins).toEqual([]) // a junção antiga não é mais usada
    expect(mainDataset(doc).calculated?.[0]?.label).toBe('Anos de casa')

    doc = removeColumn(doc, TABLE, 'anos_no_departamento')
    expect(mainDataset(doc).calculated).toBeUndefined()
  })
})

const tableAt = (doc: Definition, index: number) => doc.layout.body[index] as DataTableBlock

describe('só os totais de cada grupo', () => {
  it('precisa de agrupamento e de total por grupo; sai sozinho quando eles saem', () => {
    let doc = start()
    expect(canSummarize(doc, tableAt(doc, TABLE))).toBe(false)
    doc = setSummary(doc, TABLE, true)
    expect(tableAt(doc, TABLE).summary).toBeUndefined()
    const dataset = mainDataset(doc)
    dataset.fields.push({ key: 'depto', ref: { table: 'root', column: 'department_id' } })
    dataset.group_by = ['depto']
    doc = addTotal(doc, TABLE, { fn: 'count', of: null, label: 'Quantidade', place: 'group' })
    doc = setSummary(doc, TABLE, true)
    expect(tableAt(doc, TABLE).summary).toBe(true)
    doc = removeGroupLevel(doc, 0)
    expect(tableAt(doc, TABLE).summary).toBeUndefined()
  })
})

describe('os primeiros N e os grupos pelos totais', () => {
  it('limita, filtra e ordena os grupos; tirar o total ou o resumo limpa o que dependia dele', () => {
    let doc = setTop(start(), TABLE, 10)
    expect(tableAt(doc, TABLE).top).toBe(10)
    doc = setTop(doc, TABLE, 5000)
    expect(tableAt(doc, TABLE).top).toBe(1000)
    doc = setTop(doc, TABLE, null)
    expect(tableAt(doc, TABLE).top).toBeUndefined()

    const dataset = mainDataset(doc)
    dataset.fields.push({ key: 'depto', ref: { table: 'root', column: 'department_id' } })
    dataset.group_by = ['depto']
    doc = addTotal(doc, TABLE, { fn: 'count', of: null, label: 'Quantidade', place: 'group' })
    doc = setSummary(doc, TABLE, true)
    doc = addGroupCondition(doc, TABLE, 'quantidade')
    doc = updateGroupCondition(doc, TABLE, 0, { operator: 'between' })
    expect(tableAt(doc, TABLE).group_filter).toEqual([{ key: 'quantidade', operator: 'between', value: [0, 0] }])
    doc = setGroupOrder(doc, TABLE, { key: 'quantidade', dir: 'desc' })
    doc = removeTotal(doc, TABLE, 'quantidade')
    const table = tableAt(doc, TABLE)
    expect([table.group_filter, table.group_order, table.summary]).toEqual([undefined, undefined, undefined])
  })
})

describe('percentual do total', () => {
  it('coluna de % sobre uma soma; tirar o total tira o percentual', () => {
    let doc = start()
    expect(shareTotals(doc, tableAt(doc, TABLE), 'report')).toEqual([])
    const dataset = mainDataset(doc)
    dataset.fields.push({ key: 'salario', ref: { table: 'root', column: 'salary' } })
    doc = addTotal(doc, TABLE, { fn: 'sum', of: 'salario', label: 'Folha', place: 'report' })
    const [total] = shareTotals(doc, tableAt(doc, TABLE), 'report')
    expect(total).toBeDefined()
    doc = addShare(doc, TABLE, total!, 'report', '% Folha')
    expect(tableAt(doc, TABLE).shares).toEqual([{ key: 'folha_2', label: '% Folha', total, within: 'report' }])
    doc = removeTotal(doc, TABLE, total!)
    expect(tableAt(doc, TABLE).shares).toBeUndefined()
  })
})

describe('layout: cores e uma página por grupo', () => {
  it('guarda as regras da coluna e a página por grupo (que sai sem agrupamento)', () => {
    let doc = start()
    const key = tableAt(doc, TABLE).columns[0]!.key
    doc = setHighlights(doc, TABLE, key, [{ operator: 'greater_than', value: 10000, tone: 'red' }])
    expect(tableAt(doc, TABLE).columns[0]!.highlights).toEqual([{ operator: 'greater_than', value: 10000, tone: 'red' }])
    doc = setHighlights(doc, TABLE, key, [])
    expect(tableAt(doc, TABLE).columns[0]!.highlights).toBeUndefined()
    doc = setPagePerGroup(doc, TABLE, true)
    expect(tableAt(doc, TABLE).page_per_group).toBeUndefined() // sem agrupamento, não liga
    const dataset = mainDataset(doc)
    dataset.fields.push({ key: 'depto', ref: { table: 'root', column: 'department_id' } })
    dataset.group_by = ['depto']
    doc = setPagePerGroup(doc, TABLE, true)
    expect(tableAt(doc, TABLE).page_per_group).toBe(true)
    doc = removeGroupLevel(doc, 0)
    expect(tableAt(doc, TABLE).page_per_group).toBeUndefined()
  })
})

describe('gráficos', () => {
  it('precisa de agrupamento; entra a quantidade se faltar; sai com o total ou o agrupamento', () => {
    let doc = start()
    expect(canChart(doc)).toBe(false)
    expect(prepareChart(doc)).toBeNull()
    doc = addGroupLevel(doc, { path: [DEPARTMENT], column: 'name', label: 'Nome do departamento' })
    const prepared = prepareChart(doc)
    expect(prepared).not.toBeNull()
    const { definition, block } = prepared!
    expect(block).toEqual({ type: 'chart', dataset: 'dados', kind: 'column', value: 'quantidade', show_values: true })
    expect(chartValues(definition)).toEqual([{ key: 'quantidade', label: 'Quantidade' }])
    doc = insertBlock(definition, 'body', block, TABLE).definition
    expect(doc.layout.body.map((b) => b.type)).toEqual(['heading', 'data_table', 'chart'])

    // Tirar o total ou mudar para “só no fim” leva o gráfico junto; tirar o agrupamento também.
    expect(removeTotal(doc, TABLE, 'quantidade').layout.body.map((b) => b.type)).toEqual(['heading', 'data_table'])
    expect(setTotalPlace(doc, TABLE, 'quantidade', 'report').layout.body.map((b) => b.type)).toEqual(['heading', 'data_table'])
    expect(setTotalPlace(doc, TABLE, 'quantidade', 'both').layout.body.map((b) => b.type)).toContain('chart')
    expect(removeGroupLevel(doc, 0).layout.body.map((b) => b.type)).toEqual(['heading', 'data_table'])
  })
})

describe('Excel: matriz, barras de dados e aba de resumo', () => {
  const grouped = () => {
    let doc = addGroupLevel(start(), { path: [DEPARTMENT], column: 'name', label: 'Nome do departamento' })
    doc = addTotal(doc, TABLE, { fn: 'count', of: null, label: 'Quantidade', place: 'both' })
    return doc
  }

  it('matriz: tabela de totais com dois agrupamentos; o total do cruzamento e a variação', () => {
    let doc = setSummary(grouped(), TABLE, true)
    expect(canPivot(doc, doc.layout.body[TABLE] as DataTableBlock)).toBe(false) // um agrupamento só
    doc = addGroupLevel(doc, { key: 'nome_completo' })
    expect(canPivot(doc, doc.layout.body[TABLE] as DataTableBlock)).toBe(true)
    doc = setPivot(doc, TABLE, { on: true, change: true })
    let table = doc.layout.body[TABLE] as DataTableBlock
    expect([table.pivot, table.pivot_value, table.pivot_change]).toEqual([true, table.group_subtotals?.[0], true])
    // Sem “só os totais”, a matriz sai junto.
    doc = setSummary(doc, TABLE, false)
    table = doc.layout.body[TABLE] as DataTableBlock
    expect([table.pivot, table.pivot_value, table.pivot_change]).toEqual([undefined, undefined, undefined])
  })

  it('barras de dados ligam e desligam por coluna', () => {
    let doc = setBar(start(), TABLE, 'salario', true)
    expect((doc.layout.body[TABLE] as DataTableBlock).bars).toEqual(['salario'])
    doc = setBar(doc, TABLE, 'salario', false)
    expect((doc.layout.body[TABLE] as DataTableBlock).bars).toBeUndefined()
  })

  it('aba de resumo: o título e a tabela de totais logo depois da lista', () => {
    const doc = addSummaryTable(grouped(), TABLE)
    expect(hasSummaryTable(doc)).toBe(true)
    expect(doc.layout.body.slice(TABLE + 1).map((b) => b.type)).toEqual(['heading', 'data_table'])
    const summary = doc.layout.body[TABLE + 2] as DataTableBlock
    expect([summary.summary, summary.group_subtotals]).toEqual([true, (doc.layout.body[TABLE] as DataTableBlock).group_subtotals])
  })
})
