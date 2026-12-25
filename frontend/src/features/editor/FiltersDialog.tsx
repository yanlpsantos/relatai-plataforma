import { ArrowDown, ArrowUp, Copy, Filter, ListChecks, Plus, SlidersHorizontal, Trash2, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Select } from '@/components/ui/select'
import type { TableSummary } from '@/features/catalog/types'
import { cn } from '@/lib/utils'

import type { Definition, FieldToAdd } from './definition'
import { calcChoices, conditionInfo } from './conditionInfo'
import { FieldPicker } from './FieldPicker'
import { RelativeDateInput } from './RelativeDateInput'
import {
  type Condition,
  type FilterGroup,
  type NodePath,
  type Operator,
  type PlacedNode,
  type FilterValue,
  type Scalar,
  OPERATORS,
  addCondition,
  arity,
  asFieldType,
  askedConditions,
  duplicateNode,
  fixedView,
  isAdvanced,
  isAsked,
  moveNode,
  operatorLabel,
  paramKeys,
  removeNode,
  rootFilter,
  setConditionField,
  setFixedOp,
  setGroupOp,
  setOperator,
  setValue,
  isRelative,
} from './filters'
import { FilterSentence } from './FilterSentence'
import { AddParameter, ParametersEditor } from './ParametersEditor'
import type { TableLookup } from './resolve'
import { RowMenu } from '@/components/ui/row-menu'
import { ListValueInput, ValueInput } from './ValueInput'
import { ValuesPicker } from './ValuesPicker'

export interface FilterContext {
  definition: Definition
  lookup: TableLookup
  sourceId: string
  rootTable: TableSummary
  tables: Map<string, TableSummary>
  onChange: (definition: Definition, group?: string) => void
}

type Tab = 'parameters' | 'conditions'

const LISTABLE: (string | null)[] = ['text', 'integer']
const TEXT_SEARCH: Operator[] = ['contains', 'starts_with', 'ends_with']

/** Colunas da lista: “e/ou”, campo, condição, valor, ações. Controles baixos (h-8) para caber em linha. */
const ROW = 'grid grid-cols-[1.75rem_minmax(0,1fr)_minmax(0,0.9fr)_minmax(0,1.3fr)_4.25rem] items-start gap-2'
const COMPACT = '[&_input]:h-8 [&_select]:h-8'

const joinWord = (op: 'and' | 'or') => (op === 'and' ? 'e' : 'ou')

/** Uma condição fixa numa linha: campo, como comparar e o valor (que a pessoa não informa). */
function ConditionRow({ ctx, condition, path, op, index, count }: { ctx: FilterContext; condition: Condition; path: NodePath; op: 'and' | 'or'; index: number; count: number }) {
  const { definition, onChange } = ctx
  const info = conditionInfo(definition, condition, ctx.lookup)
  const type = asFieldType(info.type)
  const kind = arity(condition.operator)
  const [picking, setPicking] = useState(false)
  const [listing, setListing] = useState(false)
  const pathKey = path.join('.')
  const fixed = (value: FilterValue | FilterValue[] | null) => onChange(setValue(definition, path, value), `value:${pathKey}`)
  const pair = Array.isArray(condition.value) ? condition.value : [null, null]
  const canList = LISTABLE.includes(info.type) && info.columnId && (kind === 1 || kind === 'list') && !TEXT_SEARCH.includes(condition.operator)
  // Datas: fixa ou relativa (“há 90 dias”, “início do ano passado”), que acompanha o dia em que roda.
  const dated = type === 'date' || type === 'datetime'
  const one = (label: string, current: FilterValue | null, set: (v: FilterValue | null) => void) =>
    dated ? (
      <RelativeDateInput type={type} label={label} value={current} onChange={set} />
    ) : (
      <ValueInput type={type} label={label} value={isRelative(current) ? null : current} onChange={set} />
    )

  let value: ReactNode
  if (kind === 0) value = <span className="px-1 text-sm leading-8 text-slate-400">—</span>
  else if (kind === 2)
    value = (
      <div className="grid grid-cols-2 gap-2">
        {one(`${info.label}: de`, pair[0] ?? null, (v) => fixed([v ?? null, pair[1] ?? null] as FilterValue[]))}
        {one(`${info.label}: até`, pair[1] ?? null, (v) => fixed([pair[0] ?? null, v ?? null] as FilterValue[]))}
      </div>
    )
  else if (kind === 'list')
    value = (
      <ListValueInput
        type={type}
        label={`Valores de ${info.label}`}
        value={Array.isArray(condition.value) ? condition.value.filter((v): v is Scalar => !isRelative(v)) : null}
        onChange={fixed}
      />
    )
  else value = one(`Valor de ${info.label}`, Array.isArray(condition.value) ? null : (condition.value ?? null), fixed)

  return (
    <li className={cn(ROW, COMPACT, 'border-t border-slate-100 px-3 py-2 first:border-t-0')} aria-label={`Condição: ${info.label}`}>
      <span aria-hidden className="text-right text-xs leading-8 text-slate-400">
        {index > 0 ? joinWord(op) : ''}
      </span>
      <button
        type="button"
        onClick={() => setPicking(true)}
        title={info.origin.length > 2 ? info.origin.slice(1).join(' › ') : undefined}
        className="flex h-8 min-w-0 items-center rounded-md border border-slate-300 bg-white px-2.5 text-left text-sm text-ink outline-none hover:border-brand-400 focus-visible:ring-2 focus-visible:ring-brand-500"
        aria-label={`Campo: ${info.label}. Trocar campo`}
      >
        <span className="truncate">{info.label}</span>
      </button>
      <Select
        aria-label={`Como comparar ${info.label}`}
        value={condition.operator}
        onChange={(e) => onChange(setOperator(definition, path, e.target.value as Operator, type, info.label))}
        title={TEXT_SEARCH.includes(condition.operator) ? 'Maiúsculas e minúsculas não importam. Acentos dependem do banco.' : undefined}
      >
        {OPERATORS[type].map((operator) => (
          <option key={operator} value={operator}>
            {operatorLabel(operator, type)}
          </option>
        ))}
      </Select>
      <div className="flex min-w-0 items-start gap-1">
        <div className="min-w-0 flex-1">{value}</div>
        {canList && (
          <button
            type="button"
            aria-label="Escolher da lista"
            title="Escolher da lista"
            onClick={() => setListing(true)}
            className="flex size-8 shrink-0 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
          >
            <ListChecks aria-hidden className="size-4" />
          </button>
        )}
      </div>
      <div className="flex items-center justify-end">
        <button
          type="button"
          aria-label="Remover condição"
          title="Remover condição"
          onClick={() => onChange(removeNode(definition, path))}
          className="flex size-8 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-red-700 focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          <Trash2 aria-hidden className="size-4" />
        </button>
        <RowMenu
          label={`Mais ações: ${info.label}`}
          items={[
            { label: 'Duplicar', icon: <Copy aria-hidden className="size-4 text-slate-500" />, onSelect: () => onChange(duplicateNode(definition, path)) },
            { label: 'Subir', icon: <ArrowUp aria-hidden className="size-4 text-slate-500" />, disabled: index === 0, onSelect: () => onChange(moveNode(definition, path, -1, isAsked)) },
            { label: 'Descer', icon: <ArrowDown aria-hidden className="size-4 text-slate-500" />, disabled: index === count - 1, onSelect: () => onChange(moveNode(definition, path, 1, isAsked)) },
          ]}
        />
      </div>

      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title="Trocar o campo da condição"
          calculations={calcChoices(definition, ctx.lookup)}
          onPick={(field: FieldToAdd, column) => {
            setPicking(false)
            onChange(setConditionField(definition, path, field, asFieldType(column.logical_type)))
          }}
          onPickCalc={(choice) => {
            setPicking(false)
            onChange(setConditionField(definition, path, { calc: choice.key }, choice.type))
          }}
          onClose={() => setPicking(false)}
        />
      )}
      {listing && info.columnId && (
        <ValuesPicker
          sourceId={ctx.sourceId}
          columnId={info.columnId}
          fieldLabel={info.label}
          multiple={kind === 'list'}
          selected={(Array.isArray(condition.value) ? condition.value : condition.value != null ? [condition.value] : []).filter((v): v is Scalar => !isRelative(v)).map((v) => (typeof v === 'boolean' ? String(v) : v))}
          onPick={(values) => {
            setListing(false)
            fixed(kind === 'list' ? values : (values[0] ?? null))
          }}
          onClose={() => setListing(false)}
        />
      )}
    </li>
  )
}

/** Parâmetro dentro de um grupo (documentos antigos): só aponta para a outra aba. */
function AskedRow({ ctx, condition, op, index, onShow }: { ctx: FilterContext; condition: Condition; op: 'and' | 'or'; index: number; onShow: () => void }) {
  const info = conditionInfo(ctx.definition, condition, ctx.lookup)
  return (
    <li className={cn(ROW, 'items-center border-t border-slate-100 px-3 py-2 text-sm text-slate-600 first:border-t-0')}>
      <span aria-hidden className="text-right text-xs text-slate-400">
        {index > 0 ? joinWord(op) : ''}
      </span>
      <span className="col-span-3 flex min-w-0 items-center gap-2">
        <SlidersHorizontal aria-hidden className="size-4 shrink-0 text-brand-700" />
        <span className="truncate">
          <strong className="font-medium text-ink">{info.label}</strong>: parâmetro de entrada
        </span>
      </span>
      <Button variant="ghost" size="sm" onClick={onShow}>
        Ver
      </Button>
    </li>
  )
}

function OpSelect({ op, onChange, label }: { op: 'and' | 'or'; onChange: (op: 'and' | 'or') => void; label: string }) {
  return (
    <label className="flex flex-wrap items-center gap-1.5 text-sm text-slate-700">
      {label}
      <Select aria-label="Como juntar as condições" value={op} onChange={(e) => onChange(e.target.value as 'and' | 'or')} className="h-8 w-auto py-0">
        <option value="and">todas</option>
        <option value="or">qualquer uma</option>
      </Select>
      das condições
    </label>
  )
}

function Rows({ ctx, op, items, onShowParameters }: { ctx: FilterContext; op: 'and' | 'or'; items: PlacedNode[]; onShowParameters: () => void }) {
  return (
    <ul>
      {items.map(({ node, path }, index) =>
        node.type === 'condition' ? (
          isAsked(node) ? (
            <AskedRow key={path.join('.')} ctx={ctx} condition={node} op={op} index={index} onShow={onShowParameters} />
          ) : (
            <ConditionRow key={path.join('.')} ctx={ctx} condition={node} path={path} op={op} index={index} count={items.length} />
          )
        ) : (
          <GroupRow key={path.join('.')} ctx={ctx} group={node} path={path} op={op} index={index} onShowParameters={onShowParameters} />
        ),
      )}
    </ul>
  )
}

/** Subgrupo: as linhas dele, recuadas, com o próprio “todas / qualquer uma”. */
function GroupRow({ ctx, group, path, op, index, onShowParameters }: { ctx: FilterContext; group: FilterGroup; path: NodePath; op: 'and' | 'or'; index: number; onShowParameters: () => void }) {
  return (
    <li className="grid grid-cols-[1.75rem_minmax(0,1fr)] gap-2 border-t border-slate-100 px-3 py-2 first:border-t-0">
      <span aria-hidden className="text-right text-xs leading-8 text-slate-400">
        {index > 0 ? joinWord(op) : ''}
      </span>
      <div className="flex flex-col gap-1 rounded-lg border border-dashed border-brand-300 bg-brand-50/30 py-1">
        <div className="flex items-center justify-between gap-2 px-3">
          <OpSelect op={group.op} label="Grupo: atende a" onChange={(next) => ctx.onChange(setGroupOp(ctx.definition, path, next))} />
          <button
            type="button"
            aria-label="Remover grupo"
            title="Remover grupo"
            onClick={() => ctx.onChange(removeNode(ctx.definition, path))}
            className="flex size-8 items-center justify-center rounded-md text-slate-500 hover:bg-slate-100 hover:text-red-700"
          >
            <Trash2 aria-hidden className="size-4" />
          </button>
        </div>
        <Rows ctx={ctx} op={group.op} items={group.items.map((item, i) => ({ node: item, path: [...path, i] }))} onShowParameters={onShowParameters} />
        <div className="px-3">
          <AddCondition ctx={ctx} where={path} label="Condição no grupo" quiet />
        </div>
      </div>
    </li>
  )
}

function AddCondition({ ctx, where, label, quiet }: { ctx: FilterContext; where: NodePath | 'new-group'; label: string; quiet?: boolean }) {
  const [picking, setPicking] = useState(false)
  return (
    <>
      <Button variant={quiet ? 'ghost' : 'secondary'} size="sm" className="self-start" onClick={() => setPicking(true)}>
        <Plus aria-hidden className="size-3.5" /> {label}
      </Button>
      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title="Filtrar por qual campo?"
          calculations={calcChoices(ctx.definition, ctx.lookup)}
          onPick={(field, column) => {
            setPicking(false)
            ctx.onChange(addCondition(ctx.definition, where, field, asFieldType(column.logical_type)))
          }}
          onPickCalc={(choice) => {
            setPicking(false)
            ctx.onChange(addCondition(ctx.definition, where, { calc: choice.key }, choice.type))
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </>
  )
}

function Conditions({ ctx, rootLabel, onShowParameters }: { ctx: FilterContext; rootLabel: string; onShowParameters: () => void }) {
  const { definition } = ctx
  const view = fixedView(definition)

  if (isAdvanced(definition)) {
    return (
      <div className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-white p-4 text-sm">
        <p className="font-medium">Filtro avançado</p>
        <p className="text-slate-600">
          <FilterSentence definition={definition} lookup={ctx.lookup} />
        </p>
        <p className="text-xs text-slate-500">Tem mais níveis do que o editor mostra. Continua valendo e é mantido ao salvar.</p>
      </div>
    )
  }

  if (view.items.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 py-12 text-center">
        <Filter aria-hidden className="size-6 text-slate-300" />
        <p className="font-medium text-ink">Nenhuma condição fixa.</p>
        <p className="max-w-md text-sm text-slate-500">Valem sempre e ninguém informa, como só os registros ativos de {rootLabel}.</p>
      </div>
    )
  }

  return (
    <section aria-label="Condições fixas" className="flex flex-col gap-2">
      {view.items.length > 1 && <OpSelect op={view.op} label="Mostrar os registros que atendem a" onChange={(op) => ctx.onChange(setFixedOp(definition, op))} />}
      <div className="rounded-lg border border-slate-200 bg-white">
        <div aria-hidden className={cn(ROW, 'border-b border-slate-200 px-3 py-2 text-xs font-medium text-slate-500')}>
          <span />
          <span>Campo</span>
          <span>Condição</span>
          <span>Valor</span>
          <span />
        </div>
        <Rows ctx={ctx} op={view.op} items={view.items} onShowParameters={onShowParameters} />
      </div>
    </section>
  )
}

function TabButton({ active, onClick, children, count }: { active: boolean; onClick: () => void; children: ReactNode; count: number }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(
        '-mb-px inline-flex items-center gap-2 border-b-2 px-1 pb-2.5 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
        active ? 'border-brand-700 text-ink' : 'border-transparent text-slate-500 hover:text-ink',
      )}
    >
      {children}
      <span className={cn('rounded-full px-1.5 text-[11px] font-semibold', active ? 'bg-primary text-on-primary' : 'bg-slate-200 text-slate-600')}>{count}</span>
    </button>
  )
}

const fixedCount = (definition: Definition): number => {
  const count = (items: FilterGroup['items']): number =>
    items.reduce((total, item) => total + (item.type === 'group' ? count(item.items) : isAsked(item) ? 0 : 1), 0)
  return count(rootFilter(definition).items)
}

const parameterCount = (definition: Definition): number => {
  const linked = new Set(askedConditions(definition).flatMap(({ condition }) => paramKeys(condition)))
  return askedConditions(definition).length + definition.data.parameters.filter((p) => !linked.has(p.key)).length
}

/**
 * Janela dos filtros, em duas partes: os parâmetros de entrada (o que a pessoa informa ao gerar o
 * relatório) e as condições fixas (valem sempre; ninguém informa).
 */
export function FiltersDialog({ ctx, rootLabel, onClose }: { ctx: FilterContext; rootLabel: string; onClose: () => void }) {
  const [tab, setTab] = useState<Tab>('parameters')
  const view = fixedView(ctx.definition)
  const advanced = isAdvanced(ctx.definition)

  return (
    <Dialog title="Filtros" onClose={onClose} size="wide">
      <button
        type="button"
        aria-label="Fechar filtros"
        onClick={onClose}
        className="absolute top-4 right-4 flex size-9 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <X aria-hidden className="size-5" />
      </button>

      {/* Abas à esquerda; à direita, o “+” da aba aberta (sempre no mesmo lugar). */}
      <div className="flex items-end justify-between gap-4 border-b border-slate-200 px-6 pt-3">
        <div role="tablist" aria-label="Partes do filtro" className="flex gap-6">
          <TabButton active={tab === 'parameters'} onClick={() => setTab('parameters')} count={parameterCount(ctx.definition)}>
            Parâmetros de entrada
          </TabButton>
          <TabButton active={tab === 'conditions'} onClick={() => setTab('conditions')} count={fixedCount(ctx.definition)}>
            Condições fixas
          </TabButton>
        </div>
        <div className="flex items-center gap-1 pb-2">
          {tab === 'parameters' ? (
            <AddParameter ctx={ctx} />
          ) : (
            !advanced && (
              <>
                {view.path.length === 0 && view.items.length > 0 && <AddCondition ctx={ctx} where="new-group" label="Grupo" quiet />}
                <AddCondition ctx={ctx} where={view.path} label="Condição" />
              </>
            )
          )}
        </div>
      </div>

      <div role="tabpanel" aria-label={tab === 'parameters' ? 'Parâmetros de entrada' : 'Condições fixas'} className="min-h-0 flex-1 overflow-y-auto bg-slate-50 px-6 py-5">
        {tab === 'parameters' ? <ParametersEditor ctx={ctx} /> : <Conditions ctx={ctx} rootLabel={rootLabel} onShowParameters={() => setTab('parameters')} />}
      </div>

      <div className="flex justify-end border-t border-slate-200 px-6 py-3">
        <Button onClick={onClose}>Concluir</Button>
      </div>
    </Dialog>
  )
}
