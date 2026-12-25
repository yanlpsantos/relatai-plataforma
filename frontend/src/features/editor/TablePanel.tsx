import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import type { TableSummary } from '@/features/catalog/types'
import { shownName } from '@/features/catalog/labels'

import { LINE_LABELS, type TableStyle } from '@/features/reports/table-style'

import { resetWidths, setTableStyle } from './appearance'
import { isNumber } from './calculations'
import { type AggregateFn, type DataTableBlock, type Definition, type Format, type GroupOperator, mainDataset, setEmptyMessage } from './definition'
import { FieldPicker } from './FieldPicker'
import type { FieldType } from './filters'
import { type OutputInfo, outputInfo, rowOutputs } from './outputs'
import { aggregateLabel, type TableLookup } from './resolve'
import {
  FN_LABELS,
  FORMATS_BY_TYPE,
  FORMAT_LABELS,
  MAX_GROUP_LEVELS,
  MAX_TOTALS,
  type NewKey,
  type TotalPlace,
  addGroupLevel,
  addGroupCondition,
  addShare,
  addSummaryTable,
  addTotal,
  canPivot,
  canSummarize,
  hasSummaryTable,
  setBar,
  setPivot,
  defaultTotalLabel,
  moveGroupLevel,
  removeGroupLevel,
  removeGroupCondition,
  removeShare,
  removeTotal,
  setGroupOrder,
  setPagePerGroup,
  setSummary,
  setTop,
  shareTotals,
  setTotalPlace,
  tableTotals,
  totalPlace,
  updateGroupCondition,
  updateTotal,
} from './table'

export interface TableContext {
  definition: Definition
  lookup: TableLookup
  sourceId: string
  rootTable: TableSummary
  tables: Map<string, TableSummary>
  onChange: (definition: Definition, group?: string) => void
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2 border-t border-slate-100 pt-4 first:border-0 first:pt-0">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {hint && <p className="-mt-1 text-xs text-slate-500">{hint}</p>}
      {children}
    </section>
  )
}

function SmallButton({ label, onClick, disabled, children }: { label: string; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="flex size-7 shrink-0 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500 disabled:opacity-30"
    >
      {children}
    </button>
  )
}

const OTHER = '__outro__'
const TOTAL_FORMATS: Format[] = ['integer', 'decimal', 'currency_brl', 'percent']

/** Escolher um campo ou cálculo do relatório — ou outro campo, pela árvore. */
export function KeyPicker({
  ctx,
  label,
  exclude,
  onPick,
}: {
  ctx: TableContext
  label: string
  exclude: string[]
  onPick: (target: NewKey) => void
}) {
  const [picking, setPicking] = useState(false)
  const options = rowOutputs(ctx.definition, ctx.lookup).filter((o) => !exclude.includes(o.key))
  return (
    <>
      <Select
        aria-label={label}
        value=""
        onChange={(e) => {
          if (e.target.value === OTHER) setPicking(true)
          else if (e.target.value) onPick({ key: e.target.value })
        }}
        className="h-9"
      >
        <option value="">{label}…</option>
        {options.map((option) => (
          <option key={option.key} value={option.key}>
            {option.label}
          </option>
        ))}
        <option value={OTHER}>Outro campo…</option>
      </Select>
      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title={label}
          onPick={(field, column) => {
            setPicking(false)
            onPick({ path: field.path, column: field.column, label: shownName(column) })
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </>
  )
}

function Grouping({ ctx }: { ctx: TableContext }) {
  const { definition, onChange } = ctx
  const levels = mainDataset(definition).group_by ?? []
  return (
    <Section title="Agrupar" hint="Separa os registros em grupos (ex.: por departamento), com o total de cada grupo.">
      {levels.length > 0 && (
        <ol className="flex flex-col gap-1">
          {levels.map((key, index) => (
            <li key={key} className="flex items-center gap-1 rounded-md bg-slate-50 px-2 py-1 text-sm">
              <span className="w-4 shrink-0 text-xs text-slate-400">{index + 1}.</span>
              <span className="min-w-0 flex-1 truncate">{outputInfo(definition, key, ctx.lookup)?.label ?? key}</span>
              <SmallButton label="Subir nível" disabled={index === 0} onClick={() => onChange(moveGroupLevel(definition, index, -1))}>
                <ArrowUp aria-hidden className="size-3.5" />
              </SmallButton>
              <SmallButton label="Descer nível" disabled={index === levels.length - 1} onClick={() => onChange(moveGroupLevel(definition, index, 1))}>
                <ArrowDown aria-hidden className="size-3.5" />
              </SmallButton>
              <SmallButton label="Remover nível" onClick={() => onChange(removeGroupLevel(definition, index))}>
                <Trash2 aria-hidden className="size-3.5" />
              </SmallButton>
            </li>
          ))}
        </ol>
      )}
      {levels.length < MAX_GROUP_LEVELS && (
        <KeyPicker ctx={ctx} label={levels.length === 0 ? 'Agrupar por' : 'Dentro de cada grupo, agrupar por'} exclude={levels} onPick={(target) => onChange(addGroupLevel(definition, target))} />
      )}
    </Section>
  )
}

/** Campos que o total aceita: soma e média só números; menor/maior não em Sim/Não. */
function acceptsOf(fn: AggregateFn, output: OutputInfo): boolean {
  if (fn === 'sum' || fn === 'avg') return isNumber(output.type)
  if (fn === 'min' || fn === 'max') return output.type !== 'boolean'
  return true
}

function totalType(fn: AggregateFn, of: OutputInfo | null): FieldType | null {
  if (fn === 'count' || fn === 'count_distinct') return 'integer'
  if (fn === 'avg') return 'decimal'
  return of?.type ?? null
}

function TotalCard({ ctx, block, table, aggregateKey }: { ctx: TableContext; block: number; table: DataTableBlock; aggregateKey: string }) {
  const { definition, onChange } = ctx
  const dataset = mainDataset(definition)
  const aggregate = dataset.aggregates?.find((a) => a.key === aggregateKey)
  if (!aggregate) return null
  const outputs = rowOutputs(definition, ctx.lookup)
  const of = aggregate.of ? (outputs.find((o) => o.key === aggregate.of) ?? null) : null
  const grouped = Boolean(dataset.group_by?.length)
  const place = totalPlace(table, aggregateKey) ?? 'report'
  const type = totalType(aggregate.fn, of)
  // Totais são números: CPF, texto etc. não fazem sentido aqui.
  const formats = type ? FORMATS_BY_TYPE[type].filter((f) => TOTAL_FORMATS.includes(f)) : []

  const changeFn = (fn: AggregateFn) => {
    // Para somar e tirar média, os campos decimais (valores em dinheiro) vêm antes dos inteiros.
    const ranked = [...outputs].sort((a, b) => Number(b.type === 'decimal') - Number(a.type === 'decimal'))
    const keepOf = of && acceptsOf(fn, of) ? of.key : (ranked.find((o) => acceptsOf(fn, o))?.key ?? null)
    const ofLabel = outputs.find((o) => o.key === keepOf)?.label ?? null
    onChange(updateTotal(definition, aggregateKey, { fn, of: fn === 'count' ? null : keepOf, label: defaultTotalLabel(fn, ofLabel), format: null }))
  }

  return (
    <li className="flex flex-col gap-2 rounded-md border border-slate-200 p-2" aria-label={`Total: ${aggregate.label ?? aggregateKey}`}>
      <div className="flex items-center gap-1">
        <Select aria-label="Tipo de total" value={aggregate.fn} onChange={(e) => changeFn(e.target.value as AggregateFn)} className="h-8">
          {(Object.keys(FN_LABELS) as AggregateFn[]).map((fn) => (
            <option key={fn} value={fn}>
              {FN_LABELS[fn]}
            </option>
          ))}
        </Select>
        <SmallButton label="Remover total" onClick={() => onChange(removeTotal(definition, block, aggregateKey))}>
          <Trash2 aria-hidden className="size-3.5" />
        </SmallButton>
      </div>
      {aggregate.fn !== 'count' && (
        <Select
          aria-label="De qual campo"
          value={aggregate.of ?? ''}
          onChange={(e) => {
            const target = outputs.find((o) => o.key === e.target.value)
            onChange(updateTotal(definition, aggregateKey, { of: e.target.value, label: defaultTotalLabel(aggregate.fn, target?.label ?? null), format: null }))
          }}
          className="h-8"
        >
          {outputs
            .filter((o) => acceptsOf(aggregate.fn, o))
            .map((o) => (
              <option key={o.key} value={o.key}>
                {o.label}
              </option>
            ))}
        </Select>
      )}
      <Input
        aria-label="Nome do total"
        value={aggregate.label ?? ''}
        maxLength={120}
        onChange={(e) => onChange(updateTotal(definition, aggregateKey, { label: e.target.value }), `total-label:${aggregateKey}`)}
        className="h-8"
      />
      <div className="grid grid-cols-2 gap-1">
        <Select aria-label="Onde aparece" value={grouped ? place : 'report'} disabled={!grouped} onChange={(e) => onChange(setTotalPlace(definition, block, aggregateKey, e.target.value as TotalPlace))} className="h-8">
          <option value="report">No fim</option>
          <option value="group">Em cada grupo</option>
          <option value="both">Nos dois</option>
        </Select>
        {formats.length > 1 ? (
          <Select aria-label="Formato do total" value={aggregate.format ?? ''} onChange={(e) => onChange(updateTotal(definition, aggregateKey, { format: (e.target.value || null) as Format | null }))} className="h-8">
            <option value="">Formato automático</option>
            {formats.map((format) => (
              <option key={format} value={format}>
                {FORMAT_LABELS[format]}
              </option>
            ))}
          </Select>
        ) : (
          <span />
        )}
      </div>
    </li>
  )
}

function Totals({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const { definition, onChange } = ctx
  const keys = tableTotals(table)
  const grouped = Boolean(mainDataset(definition).group_by?.length)
  return (
    <Section title="Totais" hint={grouped ? 'No fim da tabela, em cada grupo ou nos dois.' : 'Aparecem no fim da tabela.'}>
      {keys.length > 0 && (
        <ul className="flex flex-col gap-2">
          {keys.map((key) => (
            <TotalCard key={key} ctx={ctx} block={block} table={table} aggregateKey={key} />
          ))}
        </ul>
      )}
      {keys.length < MAX_TOTALS && (
        <Button
          variant="secondary"
          size="sm"
          className="self-start"
          onClick={() => onChange(addTotal(definition, block, { fn: 'count', of: null, label: 'Quantidade', place: grouped ? 'both' : 'report' }))}
        >
          <Plus aria-hidden className="size-3.5" /> Total
        </Button>
      )}
      {grouped && table.summary && <GroupsBy ctx={ctx} block={block} table={table} />}
      {grouped && !table.summary && (
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={table.page_per_group ?? false}
            onChange={(e) => onChange(setPagePerGroup(definition, block, e.target.checked))}
            className="size-4 accent-brand-700"
          />
          Uma página para cada grupo (no Excel, uma aba)
        </label>
      )}
      {grouped && !table.summary && canSummarize(definition, table) && !hasSummaryTable(definition) && (
        <Button variant="secondary" size="sm" className="self-start" onClick={() => onChange(addSummaryTable(definition, block))}>
          <Plus aria-hidden className="size-3.5" /> Tabela de resumo (aba no Excel)
        </Button>
      )}
      {grouped && (
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={table.summary ?? false}
            disabled={!canSummarize(definition, table)}
            onChange={(e) => onChange(setSummary(definition, block, e.target.checked))}
            className="mt-0.5 size-4 accent-brand-700"
          />
          <span>
            Mostrar só os totais de cada grupo
            <span className="block text-xs text-slate-500">
              {canSummarize(definition, table)
                ? 'Uma linha por grupo (ex.: cada departamento e a quantidade), sem a lista de registros.'
                : 'Inclua um total em cada grupo (ex.: a quantidade) para usar.'}
            </span>
          </span>
        </label>
      )}
      {table.summary && <Pivot ctx={ctx} block={block} table={table} />}
    </Section>
  )
}

/** Matriz (tabela cruzada): o último agrupamento vira colunas, um total em cada cruzamento. */
function Pivot({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const { definition, onChange } = ctx
  const dataset = mainDataset(definition)
  const levels = dataset.group_by ?? []
  const across = levels.at(-1)
  const acrossLabel = across ? (outputInfo(definition, across, ctx.lookup)?.label ?? across) : ''
  const possible = canPivot(definition, table)
  const subtotals = table.group_subtotals ?? []
  return (
    <div className="flex flex-col gap-2 border-t border-slate-100 pt-3">
      <label className="flex items-start gap-2 text-sm text-slate-700">
        <input
          type="checkbox"
          checked={table.pivot ?? false}
          disabled={!possible}
          onChange={(e) => onChange(setPivot(definition, block, { on: e.target.checked }))}
          className="mt-0.5 size-4 accent-brand-700"
        />
        <span>
          Matriz (tabela dinâmica)
          <span className="block text-xs text-slate-500">
            {possible
              ? `“${acrossLabel}” vira as colunas, com um total em cada cruzamento.`
              : 'Agrupe por dois campos: o último vira as colunas (ex.: departamento e mês).'}
          </span>
        </span>
      </label>
      {table.pivot && (
        <>
          {subtotals.length > 1 && (
            <FormField label="Em cada cruzamento">
              <Select value={table.pivot_value ?? subtotals[0]} onChange={(e) => onChange(setPivot(definition, block, { value: e.target.value }))}>
                {subtotals.map((key) => (
                  <option key={key} value={key}>
                    {aggregateLabel(dataset, key)}
                  </option>
                ))}
              </Select>
            </FormField>
          )}
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={table.pivot_change ?? false}
              onChange={(e) => onChange(setPivot(definition, block, { change: e.target.checked }))}
              className="mt-0.5 size-4 accent-brand-700"
            />
            <span>
              Comparar as colunas
              <span className="block text-xs text-slate-500">A variação em % de cada coluna sobre a anterior (ex.: este mês x mês passado).</span>
            </span>
          </label>
        </>
      )}
    </div>
  )
}

/** Barras de dados: as colunas de número que podem ter (na tabela de totais, os totais). */
function Bars({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const { definition, onChange } = ctx
  const dataset = mainDataset(definition)
  const shares = (table.shares ?? []).map((share) => ({ key: share.key, label: share.label ?? '% do total' }))
  const numeric = (key: string) => {
    const type = outputInfo(definition, key, ctx.lookup)?.type
    return type === 'integer' || type === 'decimal'
  }
  const options = table.summary
    ? [...(table.pivot ? [table.pivot_value ?? table.group_subtotals?.[0]] : (table.group_subtotals ?? []))]
        .filter((key): key is string => Boolean(key))
        .map((key) => ({ key, label: aggregateLabel(dataset, key) }))
        .concat(table.pivot ? [] : shares)
    : table.columns
        .filter((column) => numeric(column.key))
        .map((column) => ({ key: column.key, label: column.title ?? outputInfo(definition, column.key, ctx.lookup)?.label ?? column.key }))
        .concat(shares)
  if (options.length === 0) return null
  const on = new Set(table.bars ?? [])
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 text-sm font-medium text-slate-700">Barras de dados</legend>
      {options.map((option) => (
        <label key={option.key} className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={on.has(option.key)}
            onChange={(e) => onChange(setBar(definition, block, option.key, e.target.checked))}
            className="size-4 accent-brand-700"
          />
          {option.label}
        </label>
      ))}
    </fieldset>
  )
}

const GROUP_OPERATORS: [GroupOperator, string][] = [
  ['greater_than', 'maior que'],
  ['greater_or_equal', 'maior ou igual a'],
  ['less_than', 'menor que'],
  ['less_or_equal', 'menor ou igual a'],
  ['equals', 'igual a'],
  ['not_equals', 'diferente de'],
  ['between', 'entre'],
]

/** Na tabela de totais: a ordem dos grupos por um total e “só os grupos em que…”. */
function GroupsBy({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const { definition, onChange } = ctx
  const dataset = mainDataset(definition)
  const subtotals = table.group_subtotals ?? []
  const label = (key: string) => aggregateLabel(dataset, key)
  const order = table.group_order
  const number = (text: string) => {
    const parsed = Number(text.replace(/\./g, '').replace(',', '.'))
    return Number.isFinite(parsed) ? parsed : 0
  }
  return (
    <div className="flex flex-col gap-3 rounded-md border border-slate-200 p-3">
      <FormField label="Ordem dos grupos">
        <Select
          value={order ? `${order.key}:${order.dir}` : ''}
          onChange={(e) => {
            const [key, dir] = e.target.value.split(':')
            onChange(setGroupOrder(definition, block, key ? { key, dir: dir as 'asc' | 'desc' } : null))
          }}
        >
          <option value="">Pelo próprio grupo (A → Z)</option>
          {subtotals.flatMap((key) => [
            <option key={`${key}:desc`} value={`${key}:desc`}>
              {label(key)}: maior primeiro
            </option>,
            <option key={`${key}:asc`} value={`${key}:asc`}>
              {label(key)}: menor primeiro
            </option>,
          ])}
        </Select>
      </FormField>
      <div className="flex flex-col gap-2 text-sm">
        <span className="font-medium text-slate-700">Só os grupos em que</span>
        {(table.group_filter ?? []).map((condition, index) => {
          const pair = Array.isArray(condition.value) ? condition.value : [condition.value, condition.value]
          return (
            <div key={index} className="flex flex-wrap items-center gap-1.5" aria-label={`Condição dos grupos ${index + 1}`}>
              <Select aria-label="Total" value={condition.key} onChange={(e) => onChange(updateGroupCondition(definition, block, index, { key: e.target.value }))}>
                {subtotals.map((key) => (
                  <option key={key} value={key}>
                    {label(key)}
                  </option>
                ))}
              </Select>
              <Select
                aria-label="Comparação"
                value={condition.operator}
                onChange={(e) => onChange(updateGroupCondition(definition, block, index, { operator: e.target.value as GroupOperator }))}
              >
                {GROUP_OPERATORS.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </Select>
              <Input
                aria-label="Valor"
                className="w-24"
                inputMode="decimal"
                defaultValue={String(pair[0] ?? '')}
                onBlur={(e) =>
                  onChange(updateGroupCondition(definition, block, index, { value: condition.operator === 'between' ? [number(e.target.value), Number(pair[1])] : number(e.target.value) }))
                }
              />
              {condition.operator === 'between' && (
                <>
                  <span className="text-slate-500">e</span>
                  <Input
                    aria-label="Valor final"
                    className="w-24"
                    inputMode="decimal"
                    defaultValue={String(pair[1] ?? '')}
                    onBlur={(e) => onChange(updateGroupCondition(definition, block, index, { value: [Number(pair[0]), number(e.target.value)] }))}
                  />
                </>
              )}
              <SmallButton label="Remover condição dos grupos" onClick={() => onChange(removeGroupCondition(definition, block, index))}>
                <Trash2 aria-hidden className="size-3.5" />
              </SmallButton>
            </div>
          )
        })}
        {subtotals[0] && (
          <Button variant="ghost" size="sm" className="self-start" onClick={() => onChange(addGroupCondition(definition, block, subtotals[0]!))}>
            <Plus aria-hidden className="size-3.5" /> Condição dos grupos
          </Button>
        )}
      </div>
    </div>
  )
}

/** Colunas de % do total: “% do salário no departamento”, “% de cada departamento na folha”. */
function Shares({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const { definition, onChange } = ctx
  const dataset = mainDataset(definition)
  const grouped = Boolean(dataset.group_by?.length)
  const [within, setWithin] = useState<'group' | 'report'>(grouped && !table.summary ? 'group' : 'report')
  const where = table.summary || !grouped ? 'report' : within
  const options = shareTotals(definition, table, where)
  const [total, setTotal] = useState('')
  const chosen = options.includes(total) ? total : (options[0] ?? '')
  return (
    <Section
      title="Percentual do total"
      hint={table.summary ? 'Quanto cada grupo representa do total geral.' : 'Quanto cada linha representa do total do grupo ou do relatório.'}
    >
      {(table.shares ?? []).map((share) => (
        <div key={share.key} className="flex items-center justify-between gap-2 text-sm">
          <span className="truncate">
            {share.label ?? share.key}{' '}
            <span className="text-slate-500">
              ({aggregateLabel(dataset, share.total)}, {share.within === 'group' ? 'do grupo' : 'do total geral'})
            </span>
          </span>
          <SmallButton label={`Remover ${share.label ?? share.key}`} onClick={() => onChange(removeShare(definition, block, share.key))}>
            <Trash2 aria-hidden className="size-3.5" />
          </SmallButton>
        </div>
      ))}
      {options.length === 0 ? (
        <p className="text-xs text-slate-500">
          {table.summary ? 'Inclua um total por grupo (quantidade ou soma) para usar.' : 'Inclua um total de soma (ex.: do salário) para usar.'}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-1.5 text-sm">
          <Select aria-label="Percentual de qual total" value={chosen} onChange={(e) => setTotal(e.target.value)}>
            {options.map((key) => (
              <option key={key} value={key}>
                {aggregateLabel(dataset, key)}
              </option>
            ))}
          </Select>
          {grouped && !table.summary && (
            <Select aria-label="Sobre o quê" value={within} onChange={(e) => setWithin(e.target.value as 'group' | 'report')}>
              <option value="group">do grupo</option>
              <option value="report">do total geral</option>
            </Select>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              const name = aggregateLabel(dataset, chosen)
              onChange(addShare(definition, block, chosen, where, `% ${name}${where === 'group' ? ' no grupo' : ''}`))
            }}
          >
            <Plus aria-hidden className="size-3.5" /> Coluna de %
          </Button>
        </div>
      )}
    </Section>
  )
}

/** “Só os primeiros N” (registros, ou grupos na tabela de totais), pela ordem do relatório. */
function Top({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const what = table.summary ? 'grupos' : 'registros'
  return (
    <Section title="Quantos mostrar" hint={`Os primeiros ${what}, pela ordem do relatório (ex.: os 10 maiores salários). Os totais contam só eles.`}>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input
          type="checkbox"
          checked={table.top != null}
          onChange={(e) => ctx.onChange(setTop(ctx.definition, block, e.target.checked ? 10 : null))}
          className="size-4 accent-brand-700"
        />
        Só os primeiros
        {table.top != null && (
          <Input
            aria-label={`Quantos ${what}`}
            className="h-8 w-20"
            inputMode="numeric"
            value={String(table.top)}
            onChange={(e) => ctx.onChange(setTop(ctx.definition, block, Number(e.target.value.replace(/\D/g, '')) || 1), `top:${block}`)}
          />
        )}
        {table.top != null && <span>{what}</span>}
      </label>
    </Section>
  )
}

function Appearance({ ctx, block, table }: { ctx: TableContext; block: number; table: DataTableBlock }) {
  const style = table.style ?? {}
  const withWidths = table.columns.some((c) => c.width_pct != null)
  const change = (patch: TableStyle) => ctx.onChange(setTableStyle(ctx.definition, block, patch))
  return (
    <Section title="Aparência">
      <FormField label="Linhas da tabela">
        <Select value={style.lines ?? 'rows'} onChange={(e) => change({ lines: e.target.value as TableStyle['lines'] })}>
          {Object.entries(LINE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </FormField>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={style.striped ?? false} onChange={(e) => change({ striped: e.target.checked })} className="size-4 accent-brand-700" />
        Linhas alternadas em cinza (zebrado)
      </label>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={style.compact ?? false} onChange={(e) => change({ compact: e.target.checked })} className="size-4 accent-brand-700" />
        Compacta (letra menor, mais linhas por página)
      </label>
      <Bars ctx={ctx} block={block} table={table} />
      <div className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-slate-700">Largura das colunas</span>
        {withWidths ? (
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-600">Definida por você.</span>
            <Button variant="ghost" size="sm" onClick={() => ctx.onChange(resetWidths(ctx.definition, block))}>
              Voltar ao automático
            </Button>
          </div>
        ) : (
          <span className="text-slate-600">Automática, pelo conteúdo. Arraste a borda de um título na folha para mudar.</span>
        )}
      </div>
    </Section>
  )
}

export function TablePanel({ ctx, block, rootLabel }: { ctx: TableContext; block: number; rootLabel: string }) {
  const table = ctx.definition.layout.body[block]
  if (table?.type !== 'data_table') return null
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-slate-600">
        Uma linha para cada registro de <strong className="font-medium text-ink">{rootLabel}</strong>.{' '}
        {table.columns.length === 1 ? '1 coluna.' : `${table.columns.length} colunas.`}
      </p>
      <Grouping ctx={ctx} />
      <Totals ctx={ctx} block={block} table={table} />
      <Shares ctx={ctx} block={block} table={table} />
      <Top ctx={ctx} block={block} table={table} />
      <Appearance ctx={ctx} block={block} table={table} />
      <Section title="Sem registros">
        <FormField label="Mensagem quando não houver registros" hint="Em branco, usa “Nenhum registro encontrado.”">
          <Input
            value={table.empty_message ?? ''}
            placeholder="Nenhum registro encontrado."
            maxLength={120}
            onChange={(e) => ctx.onChange(setEmptyMessage(ctx.definition, block, e.target.value), `empty:${block}`)}
          />
        </FormField>
      </Section>
    </div>
  )
}
