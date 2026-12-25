import { Plus, Trash2 } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { shownName } from '@/features/catalog/labels'
import type { Column, LogicalType, TableSummary } from '@/features/catalog/types'
import { cn } from '@/lib/utils'

import {
  type Anniversary,
  type CalcSpec,
  type DatePart,
  type Expr,
  type MathOp,
  type Unit,
  buildExpr,
  CONDITION_FNS,
  explainExpr,
  MATH_LABELS,
  MAX_CONCAT,
  TEMPLATES,
  UNIT_LABELS,
} from './calculations'
import { type Dataset, type FieldRef, type FieldToAdd, ensureField } from './definition'
import { FieldPicker } from './FieldPicker'
import { FormulaError, formulaText, MAX_FORMULA, parseFormula } from './formula'
import { refInfo, type TableLookup } from './resolve'
import type { SpecBuilder } from './table'
import { parseValue } from './values'

/** Campo escolhido: um que o relatório já usa (ref) ou um novo, pelas ligações (add). */
type Pick = { ref: FieldRef; label: string } | { add: FieldToAdd; label: string }
type Side = { pick: Pick | null } | { number: string }

interface Draft {
  template: CalcSpec['template']
  unit: Unit
  part: DatePart
  when: Anniversary
  a: Pick | null
  b: Pick | null
  parts: (Pick | null)[]
  separator: string
  left: Side
  right: Side
  op: MathOp
  decimals: number | null
  /** Fórmula livre: o texto e os campos inseridos pelo botão (nome entre colchetes → campo). */
  formula: string
  refs: Record<string, Pick>
}

export interface CalcContext {
  sourceId: string
  rootTable: TableSummary
  tables: Map<string, TableSummary>
  lookup: TableLookup
  dataset: Dataset
}

const DATES: LogicalType[] = ['date', 'datetime']
const PART_NAMES: Record<DatePart, string> = { year: 'Ano', month: 'Mês', day: 'Dia' }
const NUMBERS: LogicalType[] = ['integer', 'decimal']
const TEXTS: LogicalType[] = ['text']

/** Todos os campos usados numa expressão. */
function refsIn(expr: Expr): FieldRef[] {
  if ('field' in expr) return [expr.field]
  return 'fn' in expr ? (expr.args ?? []).flatMap(refsIn) : []
}

function fromSpec(spec: CalcSpec | null, name: (ref: FieldRef) => string): Draft {
  const pick = (ref: FieldRef): Pick => ({ ref, label: name(ref) })
  const side = (o: { field: FieldRef } | { value: number }): Side =>
    'field' in o ? { pick: pick(o.field) } : { number: String(o.value).replace('.', ',') }
  const base: Draft = {
    template: spec?.template ?? 'elapsed',
    unit: 'years',
    part: 'year',
    when: 'this_year',
    a: null,
    b: null,
    parts: [null, null],
    separator: ' ',
    left: { pick: null },
    right: { pick: null },
    op: 'multiply',
    decimals: null,
    formula: '',
    refs: {},
  }
  if (!spec) return base
  switch (spec.template) {
    case 'formula':
      return {
        ...base,
        formula: formulaText(spec.expr, name),
        refs: Object.fromEntries(refsIn(spec.expr).map((ref) => [name(ref), pick(ref)])),
      }
    case 'elapsed':
      return { ...base, unit: spec.unit, a: pick(spec.from) }
    case 'date_diff':
      return { ...base, unit: spec.unit, a: pick(spec.start), b: pick(spec.end) }
    case 'date_part':
      return { ...base, part: spec.part, a: pick(spec.of) }
    case 'anniversary':
      return { ...base, when: spec.when, a: pick(spec.of) }
    case 'concat':
      return { ...base, parts: spec.parts.map(pick), separator: spec.separator }
    case 'math':
      return { ...base, left: side(spec.left), right: side(spec.right), op: spec.op, decimals: spec.decimals }
  }
}

function numberOf(side: Side): number | undefined {
  if (!('number' in side)) return undefined
  const value = parseValue('decimal', side.number)
  return typeof value === 'number' ? value : undefined
}

const resolve = (dataset: Dataset, pick: Pick): FieldRef => ('ref' in pick ? pick.ref : ensureField(dataset, pick.add.path, pick.add.column))

/**
 * A fórmula livre como expressão. Um nome entre colchetes é: um campo inserido pelo botão, um campo
 * do relatório (pelo nome que aparece) ou outro cálculo (a conta dele entra no lugar).
 */
function formulaExpr(draft: Draft, dataset: Dataset, ctx: CalcContext, editing: string | null, name: (ref: FieldRef) => string): Expr {
  const wanted = (text: string) => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').trim()
  const expr = parseFormula(draft.formula, (raw) => {
    const picked = draft.refs[raw] ?? Object.entries(draft.refs).find(([key]) => wanted(key) === wanted(raw))?.[1]
    if (picked) return { field: resolve(dataset, picked) }
    const field = dataset.fields.find((f) => wanted(name(f.ref)) === wanted(raw) || wanted(refInfo(dataset, f.ref, ctx.lookup).label) === wanted(raw) || f.key === raw)
    if (field) return { field: field.ref }
    const calc = (dataset.calculated ?? []).find((c) => c.key !== editing && (wanted(c.label ?? '') === wanted(raw) || c.key === raw))
    if (calc) return calc.expr as Expr
    throw new FormulaError(`“${raw}” não é um campo do relatório. Use “Inserir campo” para escolher.`)
  })
  if ('fn' in expr && CONDITION_FNS.has(expr.fn)) {
    throw new FormulaError('Uma condição sozinha não vira valor: use se(condição; valor se sim; valor se não).')
  }
  return expr
}

/** O modelo pronto (ou null se falta algo), montado sobre o conjunto que vai ser gravado. */
function toBuilder(draft: Draft, ctx: CalcContext, editing: string | null, name: (ref: FieldRef) => string): SpecBuilder | null {
  const { a, b } = draft
  switch (draft.template) {
    case 'formula':
      return draft.formula.trim() ? (d) => ({ template: 'formula', expr: formulaExpr(draft, d, ctx, editing, name) }) : null
    case 'elapsed':
      return a ? (d) => ({ template: 'elapsed', from: resolve(d, a), unit: draft.unit }) : null
    case 'date_diff':
      return a && b ? (d) => ({ template: 'date_diff', start: resolve(d, a), end: resolve(d, b), unit: draft.unit }) : null
    case 'date_part':
      return a ? (d) => ({ template: 'date_part', of: resolve(d, a), part: draft.part }) : null
    case 'anniversary':
      return a ? (d) => ({ template: 'anniversary', of: resolve(d, a), when: draft.when }) : null
    case 'concat': {
      const parts = draft.parts.filter((p): p is Pick => p !== null)
      return parts.length >= 2 ? (d) => ({ template: 'concat', parts: parts.map((p) => resolve(d, p)), separator: draft.separator }) : null
    }
    case 'math': {
      const operand = (side: Side) => ('pick' in side ? side.pick : numberOf(side))
      const left = operand(draft.left)
      const right = operand(draft.right)
      if (left === null || left === undefined || right === null || right === undefined) return null
      const build = (d: Dataset, value: Pick | number) => (typeof value === 'number' ? { value } : { field: resolve(d, value) })
      return (d) => ({ template: 'math', left: build(d, left), op: draft.op, right: build(d, right), decimals: draft.decimals })
    }
  }
}

/** Nome sugerido enquanto a pessoa não escreve o dela: “Anos desde Data de admissão”. */
function suggest(draft: Draft): string {
  const name = (pick: Pick | null) => pick?.label.replace(/ \(.*\)$/, '') ?? ''
  const side = (s: Side) => ('pick' in s ? name(s.pick) : s.number)
  switch (draft.template) {
    case 'elapsed':
      return `${UNIT_LABELS[draft.unit]} desde ${name(draft.a)}`
    case 'date_diff':
      return `${UNIT_LABELS[draft.unit]} entre ${name(draft.a)} e ${name(draft.b)}`
    case 'date_part':
      return `${PART_NAMES[draft.part]} de ${name(draft.a)}`
    case 'anniversary':
      return draft.when === 'this_year' ? `Aniversário de ${name(draft.a)} neste ano` : `Próximo aniversário de ${name(draft.a)}`
    case 'formula':
      return ''
    case 'concat':
      return draft.parts.map(name).filter(Boolean).join(' e ')
    case 'math':
      return `${side(draft.left)} ${{ add: '+', subtract: '−', multiply: '×', divide: '÷' }[draft.op]} ${side(draft.right)}`
  }
}

function FieldSlot({
  ctx,
  label,
  value,
  types,
  onChange,
}: {
  ctx: CalcContext
  label: string
  value: Pick | null
  types: LogicalType[]
  onChange: (pick: Pick | null) => void
}) {
  const [picking, setPicking] = useState(false)
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-sm font-medium text-slate-800">{label}</span>
      <Button variant="secondary" className={cn('justify-start', !value && 'text-slate-500')} onClick={() => setPicking(true)}>
        {value ? value.label : 'Escolher campo…'}
      </Button>
      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title={label}
          accept={(column: Column) => types.includes(column.logical_type)}
          onPick={(field, column) => {
            setPicking(false)
            const via = field.path.map((s) => s.name)
            onChange({ add: field, label: via.length > 0 ? `${shownName(column)} (${via.join(' › ')})` : shownName(column) })
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  )
}

function SideInput({ ctx, label, side, onChange }: { ctx: CalcContext; label: string; side: Side; onChange: (side: Side) => void }) {
  const isNumber = 'number' in side
  return (
    <div className="flex flex-col gap-1.5 rounded-md border border-slate-200 p-2">
      <div className="flex gap-3 text-sm">
        <label className="flex items-center gap-1.5">
          <input type="radio" checked={!isNumber} onChange={() => onChange({ pick: null })} className="accent-brand-700" /> Um campo
        </label>
        <label className="flex items-center gap-1.5">
          <input type="radio" checked={isNumber} onChange={() => onChange({ number: '' })} className="accent-brand-700" /> Um número
        </label>
      </div>
      {isNumber ? (
        <FormField label={label} error={side.number.trim() && numberOf(side) === undefined ? 'Use um número, ex.: 12 ou 1,5.' : null}>
          <Input value={side.number} inputMode="decimal" onChange={(e) => onChange({ number: e.target.value })} />
        </FormField>
      ) : (
        <FieldSlot ctx={ctx} label={label} value={side.pick} types={NUMBERS} onChange={(pick) => onChange({ pick })} />
      )}
    </div>
  )
}

/** As funções à mão na fórmula livre: o que entra no texto e para que serve. */
const SNIPPETS: { insert: string; label: string; hint: string }[] = [
  { insert: 'se( ; ; )', label: 'se', hint: 'se(condição; valor se sim; valor se não)' },
  { insert: ' e ', label: 'e', hint: 'as duas condições valem' },
  { insert: ' ou ', label: 'ou', hint: 'basta uma condição valer' },
  { insert: 'vazio( )', label: 'vazio', hint: 'vazio([campo]): o campo está em branco' },
  { insert: 'hoje()', label: 'hoje', hint: 'a data de hoje' },
  { insert: 'anos_entre( ; hoje())', label: 'anos_entre', hint: 'anos completos entre duas datas (também meses_entre, dias_entre)' },
  { insert: 'ano( )', label: 'ano', hint: 'ano de uma data (também mes, dia)' },
  { insert: 'somar_anos( ; )', label: 'somar_anos', hint: 'a data n anos depois (também somar_meses, somar_dias)' },
  { insert: 'formatar_data( ; "dd/mm")', label: 'formatar_data', hint: 'dd/mm, mm/aaaa, dd/mm/aaaa, mês de aaaa, dd de mês, aaaa-mm' },
  { insert: 'nome_mes( )', label: 'nome_mes', hint: '“Março” (também dia_semana: “Segunda-feira”)' },
  { insert: 'proximo_aniversario( )', label: 'proximo_aniversario', hint: 'o próximo aniversário de uma data (nascimento, admissão)' },
  { insert: 'tempo_entre( ; hoje())', label: 'tempo_entre', hint: 'o tempo por extenso: “1 ano, 2 meses e 3 dias”' },
  { insert: 'arredondar( ; 2)', label: 'arredondar', hint: 'arredondar(número; casas)' },
  { insert: 'absoluto( )', label: 'absoluto', hint: 'o número sem sinal' },
  { insert: 'primeiro_preenchido( ; 0)', label: 'primeiro_preenchido', hint: 'o primeiro valor que não estiver em branco' },
  { insert: 'juntar( ; " - "; )', label: 'juntar', hint: 'junta textos e números inteiros' },
  { insert: 'esquerda( ; 3)', label: 'esquerda', hint: 'as primeiras letras (também direita)' },
  { insert: 'tamanho( )', label: 'tamanho', hint: 'quantidade de letras' },
  { insert: 'primeira_palavra( )', label: 'primeira_palavra', hint: 'o primeiro nome (também ultima_palavra)' },
  { insert: 'depois_de( ; "@")', label: 'depois_de', hint: 'o que vem depois de um pedaço do texto (também antes_de)' },
  { insert: 'sem_acentos( )', label: 'sem_acentos', hint: '“João” vira “Joao”' },
  { insert: 'substituir( ; " "; "")', label: 'substituir', hint: 'troca um pedaço do texto por outro' },
  { insert: 'maiusculas( )', label: 'maiusculas', hint: 'texto em maiúsculas (também minusculas, aparar)' },
]

function FormulaEditor({ ctx, draft, error, onChange }: { ctx: CalcContext; draft: Draft; error: string | null; onChange: (patch: Partial<Draft>) => void }) {
  const [picking, setPicking] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)
  const insert = (text: string) => {
    const element = box.current
    const start = element?.selectionStart ?? draft.formula.length
    const end = element?.selectionEnd ?? draft.formula.length
    const formula = draft.formula.slice(0, start) + text + draft.formula.slice(end)
    onChange({ formula })
    requestAnimationFrame(() => {
      element?.focus()
      element?.setSelectionRange(start + text.length, start + text.length)
    })
  }
  return (
    <div className="flex flex-col gap-2">
      <FormField
        label="Fórmula"
        error={error}
        hint='Campos entre colchetes, textos entre aspas, ";" entre os valores de uma função. Ex.: se([Salário] > 5000; "Alto"; "Normal").'
      >
        <textarea
          ref={box}
          rows={4}
          maxLength={MAX_FORMULA}
          spellCheck={false}
          value={draft.formula}
          onChange={(e) => onChange({ formula: e.target.value })}
          className="w-full resize-y rounded-md border border-slate-300 px-3 py-2 font-mono text-sm outline-none focus-visible:border-brand-500"
        />
      </FormField>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button variant="secondary" size="sm" onClick={() => setPicking(true)}>
          <Plus aria-hidden className="size-3.5" /> Inserir campo
        </Button>
        {SNIPPETS.map((item) => (
          <button
            key={item.label}
            type="button"
            title={item.hint}
            onClick={() => insert(item.insert)}
            className="rounded-md border border-slate-200 px-2 py-1 font-mono text-xs text-slate-700 hover:border-brand-300 hover:bg-brand-50"
          >
            {item.label}
          </button>
        ))}
      </div>
      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title="Inserir campo na fórmula"
          accept={(column: Column) => column.logical_type !== 'binary' && column.logical_type !== 'other'}
          onPick={(field, column) => {
            setPicking(false)
            const via = field.path.map((s) => s.name)
            const name = via.length > 0 ? `${shownName(column)} (${via.join(' › ')})` : shownName(column)
            onChange({ refs: { ...draft.refs, [name]: { add: field, label: name } } })
            insert(`[${name}]`)
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  )
}

export function CalcDialog({
  ctx,
  initial,
  editing = null,
  onSave,
  onClose,
}: {
  ctx: CalcContext
  initial?: { label: string; spec: CalcSpec }
  /** A chave do cálculo sendo editado (para a fórmula não usar ele mesmo). */
  editing?: string | null
  onSave: (label: string, build: SpecBuilder) => void
  onClose: () => void
}) {
  // Nome de um campo como aparece (com o caminho quando vem de uma ligação): o mesmo da fórmula.
  const nameIn = (dataset: Dataset) => (ref: FieldRef) => {
    const info = refInfo(dataset, ref, ctx.lookup)
    const via = info.origin.slice(1, -1)
    return via.length > 0 ? `${info.label} (${via.join(' › ')})` : info.label
  }
  const [draft, setDraft] = useState<Draft>(() => fromSpec(initial?.spec ?? null, nameIn(ctx.dataset)))
  const [label, setLabel] = useState(initial?.label ?? '')
  const [labelEdited, setLabelEdited] = useState(Boolean(initial))
  const update = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }))

  const builder = toBuilder(draft, ctx, editing, nameIn(ctx.dataset))
  // A conta como vai ficar (num rascunho do conjunto: os campos novos ainda não entraram). Na
  // fórmula livre, também confere o texto.
  const checked = (() => {
    if (!builder) return { preview: null, error: null }
    const scratch = structuredClone(ctx.dataset)
    try {
      return { preview: explainExpr(buildExpr(builder(scratch)), nameIn(scratch)), error: null }
    } catch (problem) {
      if (problem instanceof FormulaError) return { preview: null, error: problem.message }
      throw problem
    }
  })()
  const build = checked.error ? null : builder
  const preview = checked.preview
  const suggestion = build ? suggest(draft) : ''
  const shownLabel = labelEdited ? label : suggestion

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (build && shownLabel.trim()) onSave(shownLabel.trim(), build)
  }

  /** Passando de um modelo pronto para a fórmula livre: a conta montada vira o texto inicial. */
  const asFormula = (): Partial<Draft> => {
    if (draft.formula.trim() || !build || draft.template === 'formula') return {}
    const scratch = structuredClone(ctx.dataset)
    const expr = buildExpr(build(scratch))
    const refs = refsIn(expr)
    // Só com campos que o relatório já tem (os novos ainda não têm o caminho gravado).
    if (!refs.every((ref) => ref.table === 'root' || (ctx.dataset.joins ?? []).some((j) => j.key === ref.table))) return {}
    const name = nameIn(ctx.dataset)
    return { formula: formulaText(expr, name), refs: Object.fromEntries(refs.map((ref) => [name(ref), { ref, label: name(ref) }])) }
  }

  const unitSelect = (
    <FormField label="Contar em">
      <Select value={draft.unit} onChange={(e) => update({ unit: e.target.value as Unit })}>
        {(Object.keys(UNIT_LABELS) as Unit[]).map((unit) => (
          <option key={unit} value={unit}>
            {UNIT_LABELS[unit]} completos
          </option>
        ))}
      </Select>
    </FormField>
  )

  return (
    <Dialog title={initial ? 'Editar cálculo' : 'Novo cálculo'} description="Escolha o tipo e os campos; o RelatAI monta a conta." onClose={onClose}>
      <form onSubmit={submit} className="flex max-h-[70vh] flex-col gap-4 overflow-y-auto pr-1">
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-sm font-medium text-slate-800">Tipo de cálculo</legend>
          {TEMPLATES.map((item) => (
            <label
              key={item.template}
              className={cn(
                'flex cursor-pointer flex-col rounded-md border px-3 py-2 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-500',
                draft.template === item.template ? 'border-brand-500 bg-brand-50' : 'border-slate-200 hover:bg-slate-50',
              )}
            >
              <input
                type="radio"
                name="modelo"
                className="sr-only"
                checked={draft.template === item.template}
                onChange={() =>
                  update(item.template === 'formula' ? { template: 'formula', ...asFormula() } : { template: item.template, a: null, b: null })
                }
              />
              <span className="font-medium text-ink">{item.title}</span>
              <span className="text-xs text-slate-500">{item.example}</span>
            </label>
          ))}
        </fieldset>

        {draft.template === 'elapsed' && (
          <>
            <FieldSlot ctx={ctx} label="Desde qual data" value={draft.a} types={DATES} onChange={(a) => update({ a })} />
            {unitSelect}
            <p className="-mt-2 text-xs text-slate-500">Conta até hoje, no dia em que o relatório roda (como a idade: só completa no aniversário).</p>
          </>
        )}
        {draft.template === 'date_diff' && (
          <>
            <FieldSlot ctx={ctx} label="Data inicial" value={draft.a} types={DATES} onChange={(a) => update({ a })} />
            <FieldSlot ctx={ctx} label="Data final" value={draft.b} types={DATES} onChange={(b) => update({ b })} />
            {unitSelect}
          </>
        )}
        {draft.template === 'date_part' && (
          <>
            <FieldSlot ctx={ctx} label="Data" value={draft.a} types={DATES} onChange={(a) => update({ a })} />
            <FormField label="Parte da data">
              <Select value={draft.part} onChange={(e) => update({ part: e.target.value as DatePart })}>
                <option value="year">Ano (2025)</option>
                <option value="month">Mês (1 a 12)</option>
                <option value="day">Dia (1 a 31)</option>
              </Select>
            </FormField>
          </>
        )}
        {draft.template === 'anniversary' && (
          <>
            <FieldSlot ctx={ctx} label="Data" value={draft.a} types={DATES} onChange={(a) => update({ a })} />
            <FormField label="Qual aniversário">
              <Select value={draft.when} onChange={(e) => update({ when: e.target.value as Anniversary })}>
                <option value="this_year">O deste ano</option>
                <option value="next">O próximo (a partir de hoje)</option>
              </Select>
            </FormField>
            <p className="-mt-2 text-xs text-slate-500">
              Mesmo dia e mês da data, no ano certo — ex.: a comemoração do tempo de casa. 29/02 vira 28/02 nos anos sem 29/02.
            </p>
          </>
        )}
        {draft.template === 'concat' && (
          <>
            {draft.parts.map((part, index) => (
              <div key={index} className="flex items-end gap-1">
                <div className="flex-1">
                  <FieldSlot
                    ctx={ctx}
                    label={`Texto ${index + 1}`}
                    value={part}
                    types={TEXTS}
                    onChange={(pick) => update({ parts: draft.parts.map((p, i) => (i === index ? pick : p)) })}
                  />
                </div>
                {draft.parts.length > 2 && (
                  <button
                    type="button"
                    aria-label={`Remover texto ${index + 1}`}
                    onClick={() => update({ parts: draft.parts.filter((_, i) => i !== index) })}
                    className="mb-1 flex size-8 items-center justify-center rounded-md text-slate-400 hover:bg-slate-100 hover:text-red-700"
                  >
                    <Trash2 aria-hidden className="size-4" />
                  </button>
                )}
              </div>
            ))}
            {draft.parts.length < MAX_CONCAT && (
              <Button variant="ghost" size="sm" className="self-start" onClick={() => update({ parts: [...draft.parts, null] })}>
                <Plus aria-hidden className="size-3.5" /> Mais um texto
              </Button>
            )}
            <FormField label="Entre um texto e outro" hint="Um espaço, “ - ”, “, ”… Em branco, junta direto.">
              <Input value={draft.separator} maxLength={20} onChange={(e) => update({ separator: e.target.value })} />
            </FormField>
          </>
        )}
        {draft.template === 'formula' && <FormulaEditor ctx={ctx} draft={draft} error={checked.error} onChange={update} />}
        {draft.template === 'math' && (
          <>
            <SideInput ctx={ctx} label="Primeiro valor" side={draft.left} onChange={(left) => update({ left })} />
            <FormField label="Conta">
              <Select value={draft.op} onChange={(e) => update({ op: e.target.value as MathOp, decimals: e.target.value === 'divide' && draft.decimals === null ? 2 : draft.decimals })}>
                {(Object.keys(MATH_LABELS) as MathOp[]).map((op) => (
                  <option key={op} value={op}>
                    {MATH_LABELS[op]}
                  </option>
                ))}
              </Select>
            </FormField>
            <SideInput ctx={ctx} label="Segundo valor" side={draft.right} onChange={(right) => update({ right })} />
            <FormField label="Arredondar">
              <Select value={draft.decimals ?? ''} onChange={(e) => update({ decimals: e.target.value === '' ? null : Number(e.target.value) })}>
                <option value="">Não arredondar</option>
                {[0, 1, 2, 3, 4].map((n) => (
                  <option key={n} value={n}>
                    {n === 0 ? 'Sem casas decimais' : `${n} ${n === 1 ? 'casa decimal' : 'casas decimais'}`}
                  </option>
                ))}
              </Select>
            </FormField>
            {draft.op === 'divide' && <p className="-mt-2 text-xs text-slate-500">Dividir por zero deixa o valor em branco.</p>}
          </>
        )}

        {preview && (
          <p className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700" aria-label="Como fica a conta">
            <span className="font-medium text-ink">{shownLabel.trim() || 'Resultado'}</span> = {preview}
          </p>
        )}

        <FormField label="Nome do cálculo" hint="É o título da coluna.">
          <Input
            value={shownLabel}
            maxLength={120}
            placeholder="Ex.: Anos de casa"
            onChange={(e) => {
              setLabelEdited(true)
              setLabel(e.target.value)
            }}
          />
        </FormField>

        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button type="submit" disabled={!build || !shownLabel.trim()}>
            {initial ? 'Salvar cálculo' : 'Incluir na tabela'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
