import { describe, expect, it } from 'vitest'

import { changeWidth, fitWidths, resetWidths, resizeColumn, setColumnAlign, setTableStyle } from './appearance'
import { type DataTableBlock, type Definition, addColumn, newDefinition, removeColumn } from './definition'

const TABLE = 1

function start(): Definition {
  let doc = newDefinition({ sourceId: 'ds1', root: { schema: 'hr', table: 'employees' }, title: 'Colaboradores' })
  for (const [column, label] of [
    ['registration_number', 'Matrícula'],
    ['full_name', 'Nome completo'],
    ['salary', 'Salário'],
  ]) {
    doc = addColumn(doc, TABLE, { path: [], column: column as string, label: label as string, pathLabel: '' }, [])
  }
  return doc
}

const table = (doc: Definition) => doc.layout.body[TABLE] as DataTableBlock
const widths = (doc: Definition) => table(doc).columns.map((c) => c.width_pct)

describe('larguras das colunas', () => {
  it('converte medidas quaisquer em inteiros que somam 100', () => {
    expect(fitWidths([86, 89, 117])).toEqual([30, 30, 40])
    expect(fitWidths([1, 1, 1])).toEqual([34, 33, 33])
    const tiny = fitWidths([1, 1000, 1000])
    expect(tiny.reduce((a, b) => a + b, 0)).toBe(100)
    expect(Math.min(...tiny)).toBe(5) // ninguém some
  })

  it('arrastar a borda troca largura com a vizinha e passa a definir todas', () => {
    const doc = resizeColumn(start(), TABLE, 0, -10, [86, 89, 117])
    expect(widths(doc)).toEqual([20, 40, 40])
    // Não passa do mínimo nem da vizinha.
    expect(widths(resizeColumn(doc, TABLE, 0, -50, [20, 40, 40]))).toEqual([5, 55, 40])
    expect(widths(resizeColumn(doc, TABLE, 0, 50, [20, 40, 40]))).toEqual([55, 5, 40])
    // A última coluna não tem borda para arrastar; pelo painel, troca com a da esquerda.
    expect(resizeColumn(doc, TABLE, 2, 5, [20, 40, 40])).toBe(doc)
    expect(widths(changeWidth(doc, TABLE, 2, 2, [20, 40, 40]))).toEqual([20, 38, 42])
    expect(widths(resetWidths(doc, TABLE))).toEqual([undefined, undefined, undefined])
  })

  it('incluir ou retirar coluna reajusta as larguras para somar 100%', () => {
    const doc = resizeColumn(start(), TABLE, 0, 0, [20, 40, 40])
    const added = addColumn(doc, TABLE, { path: [], column: 'admission_date', label: 'Admissão', pathLabel: '' }, [])
    expect(widths(added).reduce((a, b) => (a ?? 0) + (b ?? 0), 0)).toBe(100)
    expect(widths(added)[3]).toBeGreaterThanOrEqual(25) // a nova ganha a média
    const removed = removeColumn(doc, TABLE, table(doc).columns[0]?.key ?? '')
    expect(widths(removed)).toEqual([50, 50])
    // Sem larguras definidas, continua no automático.
    expect(widths(removeColumn(start(), TABLE, 'matricula'))).toEqual([undefined, undefined])
  })
})

describe('alinhamento e estilo', () => {
  it('guarda só o que difere do padrão', () => {
    const key = table(start()).columns[0]?.key ?? ''
    let doc = setColumnAlign(start(), TABLE, key, 'center')
    expect(table(doc).columns[0]?.align).toBe('center')
    doc = setColumnAlign(doc, TABLE, key, null)
    expect(table(doc).columns[0]).not.toHaveProperty('align')

    doc = setTableStyle(doc, TABLE, { lines: 'grid', striped: true })
    expect(table(doc).style).toEqual({ lines: 'grid', striped: true })
    doc = setTableStyle(doc, TABLE, { compact: true, striped: false })
    expect(table(doc).style).toEqual({ lines: 'grid', compact: true })
    doc = setTableStyle(doc, TABLE, { lines: 'rows', compact: false })
    expect(table(doc)).not.toHaveProperty('style')
  })
})
