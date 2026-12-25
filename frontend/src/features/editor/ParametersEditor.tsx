import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { useQueryClient } from '@tanstack/react-query'
import { ChevronDown, Database, GripVertical, ListChecks, Plus, Replace, SlidersHorizontal, TextCursorInput, Trash2 } from 'lucide-react'
import { useState, type CSSProperties } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { useMenu } from '@/components/ui/use-menu'
import { getColumnValues } from '@/features/catalog/api'
import { runError } from '@/features/reports/run-error'
import { cn } from '@/lib/utils'

import type { Definition, FieldToAdd } from './definition'
import { calcChoices, conditionInfo } from './conditionInfo'
import { FieldPicker } from './FieldPicker'
import {
  type Condition,
  type FieldType,
  type NodePath,
  type Operator,
  type Parameter,
  type ParameterOption,
  MAX_OPTIONS,
  OPERATORS,
  addParameter,
  arity,
  asFieldType,
  askedConditions,
  canBeMultiple,
  mergeOptions,
  operatorLabel,
  orderParameters,
  paramInTexts,
  paramKeys,
  removeNode,
  removeParameter,
  setOperator,
  setMultiple,
  setParameterField,
  updateParameter,
} from './filters'
import type { FilterContext } from './FiltersDialog'
import { RowMenu } from '@/components/ui/row-menu'

function OptionsEditor({ ctx, parameter, columnId }: { ctx: FilterContext; parameter: Parameter; columnId: string | null }) {
  const { definition, onChange } = ctx
  const queryClient = useQueryClient()
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null)
  const options = parameter.options ?? null
  const integer = parameter.type === 'integer'

  const setOptions = (next: ParameterOption[] | null, group?: string) => {
    const keep = next?.some((o) => o.value === parameter.default) ?? true
    onChange(updateParameter(definition, parameter.key, { options: next, ...(keep ? {} : { default: null }) }), group)
  }

  const fromDatabase = async () => {
    if (!columnId) return
    setLoading(true)
    setMessage(null)
    try {
      const result = await queryClient.fetchQuery({
        queryKey: ['column-values', ctx.sourceId, columnId],
        queryFn: () => getColumnValues(ctx.sourceId, columnId),
        staleTime: 0,
      })
      setOptions(mergeOptions(options, result.values))
      setMessage({
        text: result.truncated
          ? `O banco tem mais de ${MAX_OPTIONS} valores; a lista ficou com os ${MAX_OPTIONS} primeiros, em ordem.`
          : `${result.values.length} ${result.values.length === 1 ? 'valor trazido' : 'valores trazidos'} do banco. Dê um nome a cada um, se quiser.`,
        error: false,
      })
    } catch (error) {
      setMessage({ text: runError(error).message, error: true })
    } finally {
      setLoading(false)
    }
  }

  const change = (index: number, patch: Partial<ParameterOption>) =>
    setOptions((options ?? []).map((o, i) => (i === index ? { ...o, ...patch } : o)), `option:${parameter.key}:${index}`)

  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="sr-only">Tipo do campo</legend>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="radio" checked={options === null} onChange={() => setOptions(null)} className="size-4 accent-brand-700" />
        Livre
      </label>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="radio" checked={options !== null} onChange={() => setOptions([])} className="size-4 accent-brand-700" />
        Lista
      </label>
      {options !== null && (
        <div className="flex flex-col gap-2 pl-6">
          {options.length > 0 && (
            <div className="max-h-64 overflow-y-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-500">
                    <th scope="col" className="pb-1 font-medium">Valor no banco</th>
                    <th scope="col" className="pb-1 pl-2 font-medium">Nome que aparece</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {options.map((option, index) => (
                    <tr key={index}>
                      <td className="py-0.5">
                        <Input
                          aria-label={`Valor da opção ${index + 1}`}
                          value={String(option.value)}
                          inputMode={integer ? 'numeric' : undefined}
                          onChange={(e) => {
                            const raw = e.target.value
                            change(index, { value: integer && /^-?\d+$/.test(raw.trim()) ? Number(raw.trim()) : raw })
                          }}
                          className="h-8"
                        />
                      </td>
                      <td className="py-0.5 pl-2">
                        <Input aria-label={`Nome da opção ${index + 1}`} value={option.label} maxLength={120} onChange={(e) => change(index, { label: e.target.value })} className="h-8" />
                      </td>
                      <td className="pl-1">
                        <button
                          type="button"
                          aria-label={`Remover opção ${index + 1}`}
                          onClick={() => setOptions(options.filter((_, i) => i !== index))}
                          className="flex size-7 items-center justify-center rounded-md text-slate-400 hover:bg-slate-100 hover:text-red-700"
                        >
                          <Trash2 aria-hidden className="size-3.5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" disabled={options.length >= MAX_OPTIONS} onClick={() => setOptions([...options, { value: '', label: '' }])}>
              <Plus aria-hidden className="size-3.5" /> Opção
            </Button>
            {columnId && (
              <Button variant="secondary" size="sm" onClick={() => void fromDatabase()} disabled={loading}>
                {loading ? <Spinner /> : <Database aria-hidden className="size-3.5" />}
                {options.length > 0 ? 'Atualizar com os valores do banco' : 'Trazer os valores do banco'}
              </Button>
            )}
          </div>
          {message && <p className={message.error ? 'text-xs text-red-700' : 'text-xs text-slate-500'}>{message.text}</p>}
        </div>
      )}
    </fieldset>
  )
}

/** Uma linha: o filtro (campo e condição) e o(s) valor(es) que a pessoa informa. */
type Card = { kind: 'filter'; condition: Condition; path: NodePath; keys: string[] } | { kind: 'free'; keys: string[] }

const cardId = (card: Card) => card.keys.join('|')

function cardsOf(definition: Definition): Card[] {
  const order = definition.data.parameters.map((p) => p.key)
  const cards: Card[] = askedConditions(definition).map(({ condition, path }) => ({ kind: 'filter', condition, path, keys: paramKeys(condition) }))
  const linked = new Set(cards.flatMap((card) => card.keys))
  for (const key of order) if (!linked.has(key)) cards.push({ kind: 'free', keys: [key] })
  const first = (card: Card) => Math.min(...card.keys.map((key) => (order.includes(key) ? order.indexOf(key) : order.length)))
  return cards.sort((a, b) => first(a) - first(b))
}

/** Colunas da lista: alça, nome na tela, o que filtra, campo, vários valores, obrigatório, menu. */
const ROW = 'grid grid-cols-[1.5rem_minmax(0,1.15fr)_minmax(0,1.35fr)_9.5rem_6rem_5.5rem_2rem] items-center gap-3'

/** “Data de desligamento · está entre”: clique para trocar a condição ou o campo. */
function FilterButton({ label, origin, operator, type, onOperator, onField }: { label: string; origin: string | null; operator: Operator; type: FieldType; onOperator: (operator: Operator) => void; onField: () => void }) {
  const { open, setOpen, root } = useMenu()
  return (
    <div ref={root} className="relative min-w-0">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Filtra ${label}, ${operatorLabel(operator, type)}. Trocar`}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full min-w-0 items-center gap-1 rounded-md px-2 py-1 text-left text-sm outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <span className="min-w-0 truncate">
          {origin && <span className="text-slate-500">{origin} › </span>}
          <span className="text-ink">{label}</span>
          <span className="text-slate-500"> · {operatorLabel(operator, type)}</span>
        </span>
        <ChevronDown aria-hidden className="size-3.5 shrink-0 text-slate-400" />
      </button>
      {open && (
        <div role="menu" aria-label={`Filtro de ${label}`} className="absolute left-0 z-30 mt-1 w-60 rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
          {OPERATORS[type]
            .filter((option) => arity(option) !== 0)
            .map((option) => (
              <button
                key={option}
                type="button"
                role="menuitemradio"
                aria-checked={option === operator}
                onClick={() => {
                  setOpen(false)
                  if (option !== operator) onOperator(option)
                }}
                className={cn(
                  'flex w-full items-center rounded-md px-2.5 py-1.5 text-left text-sm outline-none hover:bg-slate-50 focus-visible:bg-slate-100',
                  option === operator ? 'font-medium text-brand-800' : 'text-slate-700',
                )}
              >
                {operatorLabel(option, type)}
              </button>
            ))}
          <div className="my-1 h-px bg-slate-100" />
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false)
              onField()
            }}
            className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm text-slate-700 outline-none hover:bg-slate-50 focus-visible:bg-slate-100"
          >
            <Replace aria-hidden className="size-3.5 text-slate-500" /> Trocar o campo…
          </button>
        </div>
      )}
    </div>
  )
}

function ParameterRow({ ctx, card }: { ctx: FilterContext; card: Card }) {
  const { definition, onChange } = ctx
  const [picking, setPicking] = useState(false)
  const [editingOptions, setEditingOptions] = useState(false)
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id: cardId(card) })
  const style: CSSProperties = { transform: CSS.Translate.toString(transform), transition }

  const parameters = card.keys.map((key) => definition.data.parameters.find((p) => p.key === key)).filter((p): p is Parameter => Boolean(p))
  const info = card.kind === 'filter' ? conditionInfo(definition, card.condition, ctx.lookup) : null
  const type = asFieldType(info?.type)
  const name = info?.label ?? parameters[0]?.label ?? card.keys[0] ?? ''
  const required = parameters.every((p) => p.required ?? true)
  const listable = parameters.some((p) => p.type === 'text' || p.type === 'integer')
  const hasList = parameters.some((p) => p.options)
  const listSize = parameters[0]?.options?.length ?? 0
  const answer = hasList ? `Lista (${listSize} ${listSize === 1 ? 'opção' : 'opções'})` : 'Livre'
  const inTexts = card.keys.some((key) => paramInTexts(definition, key))
  const range = parameters.length > 1

  const setRequired = (value: boolean) => {
    let next = definition
    for (const parameter of parameters) next = updateParameter(next, parameter.key, { required: value })
    onChange(next)
  }
  const remove = () => onChange(card.kind === 'filter' ? removeNode(definition, card.path) : removeParameter(definition, card.keys[0] ?? ''))

  return (
    <li
      ref={setNodeRef}
      style={style}
      aria-label={`Parâmetro de entrada: ${name}`}
      className={cn(ROW, 'border-t border-slate-100 bg-white px-3 py-2 first:border-t-0', isDragging && 'relative z-10 shadow-lg')}
    >
      <button
        ref={setActivatorNodeRef}
        type="button"
        aria-label={`Arrastar para reordenar: ${name}`}
        title="Arraste para mudar a ordem"
        {...attributes}
        {...listeners}
        className="flex size-6 cursor-grab items-center justify-center rounded text-slate-400 outline-none hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-brand-500 active:cursor-grabbing"
      >
        <GripVertical aria-hidden className="size-4" />
      </button>

      <div className={cn('grid min-w-0 gap-2', range && 'grid-cols-2')}>
        {parameters.map((parameter, position) => (
          <Input
            key={parameter.key}
            aria-label={range ? `Nome na tela: ${position === 0 ? 'valor inicial' : 'valor final'}` : 'Nome na tela'}
            value={parameter.label}
            maxLength={120}
            onChange={(e) => onChange(updateParameter(definition, parameter.key, { label: e.target.value }), `label:${parameter.key}`)}
            className="h-8"
          />
        ))}
      </div>

      <div className="flex min-w-0 items-center gap-1">
        {card.kind === 'filter' && info ? (
          <FilterButton
            label={info.label}
            origin={info.origin.length > 2 ? info.origin.slice(1, -1).join(' › ') : null}
            operator={card.condition.operator}
            type={type}
            onOperator={(operator) => onChange(setOperator(definition, card.path, operator, type, info.label))}
            onField={() => setPicking(true)}
          />
        ) : (
          <span className="truncate px-2 text-sm text-slate-500">Usado nos textos do relatório</span>
        )}
      </div>

      {listable ? (
        <button
          type="button"
          onClick={() => setEditingOptions(true)}
          aria-label={`Campo de ${name}: ${answer}. Alterar`}
          className="flex h-8 min-w-0 items-center gap-1.5 rounded-md px-2 text-left text-sm outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          {hasList ? <ListChecks aria-hidden className="size-4 shrink-0 text-brand-700" /> : <TextCursorInput aria-hidden className="size-4 shrink-0 text-slate-400" />}
          <span className={cn('truncate', hasList ? 'text-ink' : 'text-slate-600')}>{answer}</span>
          <ChevronDown aria-hidden className="size-3.5 shrink-0 text-slate-400" />
        </button>
      ) : (
        <span className="flex items-center gap-1.5 px-2 text-sm text-slate-400">
          <TextCursorInput aria-hidden className="size-4 shrink-0" /> Livre
        </span>
      )}

      {card.kind === 'filter' && canBeMultiple(card.condition, type) ? (
        <Switch
          checked={card.condition.operator === 'in_list'}
          onChange={(on) => onChange(setMultiple(definition, card.path, on))}
          aria-label={`Vários valores: ${name}`}
        />
      ) : (
        <span className="text-sm text-slate-400" title="Só para filtros “é igual a” ou “é um destes”, de texto ou número.">
          —
        </span>
      )}

      <Switch checked={required} onChange={setRequired} aria-label={`Obrigatório: ${name}`} />

      <RowMenu
        label={`Mais ações: ${name}`}
        items={[
          ...(card.kind === 'filter' ? [{ label: 'Trocar o campo…', icon: <Replace aria-hidden className="size-4 text-slate-500" />, onSelect: () => setPicking(true) }] : []),
          {
            label: 'Remover',
            icon: <Trash2 aria-hidden className="size-4" />,
            danger: true,
            disabled: card.kind === 'free' && inTexts,
            hint: 'Este parâmetro aparece nos textos do relatório.',
            onSelect: remove,
          },
        ]}
      />

      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title="Trocar o campo do parâmetro"
          calculations={calcChoices(definition, ctx.lookup)}
          onPick={(field: FieldToAdd, column) => {
            setPicking(false)
            if (card.kind === 'filter') onChange(setParameterField(definition, card.path, field, asFieldType(column.logical_type), field.label))
          }}
          onPickCalc={(choice) => {
            setPicking(false)
            if (card.kind === 'filter') onChange(setParameterField(definition, card.path, { calc: choice.key }, choice.type, choice.label))
          }}
          onClose={() => setPicking(false)}
        />
      )}
      {editingOptions && (
        <Dialog title={`Campo “${parameters[0]?.label ?? name}”`} onClose={() => setEditingOptions(false)}>
          <div className="flex max-h-[60svh] flex-col gap-4 overflow-y-auto">
            {parameters.map((parameter, position) => (
              <div key={parameter.key} className="flex flex-col gap-2">
                {range && <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{position === 0 ? 'Valor inicial' : 'Valor final'}</p>}
                <OptionsEditor ctx={ctx} parameter={parameter} columnId={info?.columnId ?? null} />
              </div>
            ))}
          </div>
          <Button className="self-end" onClick={() => setEditingOptions(false)}>
            Pronto
          </Button>
        </Dialog>
      )}
    </li>
  )
}

/** “+ Parâmetro”, na barra das abas (o mesmo lugar, com a lista vazia ou cheia). */
export function AddParameter({ ctx }: { ctx: FilterContext }) {
  const [picking, setPicking] = useState(false)
  return (
    <>
      <Button variant="secondary" size="sm" onClick={() => setPicking(true)}>
        <Plus aria-hidden className="size-3.5" /> Parâmetro
      </Button>
      {picking && (
        <FieldPicker
          sourceId={ctx.sourceId}
          rootTable={ctx.rootTable}
          tables={ctx.tables}
          title="Qual campo a pessoa vai informar?"
          calculations={calcChoices(ctx.definition, ctx.lookup)}
          onPick={(field, column) => {
            setPicking(false)
            ctx.onChange(addParameter(ctx.definition, field, asFieldType(column.logical_type), field.label))
          }}
          onPickCalc={(choice) => {
            setPicking(false)
            ctx.onChange(addParameter(ctx.definition, { calc: choice.key }, choice.type, choice.label))
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </>
  )
}

/** Aba “Parâmetros de entrada”: o que a pessoa informa na tela antes de gerar o relatório. */
export function ParametersEditor({ ctx }: { ctx: FilterContext }) {
  const cards = cardsOf(ctx.definition)
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  if (cards.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 py-12 text-center">
        <SlidersHorizontal aria-hidden className="size-6 text-slate-300" />
        <p className="font-medium text-ink">Nenhum parâmetro de entrada.</p>
        <p className="max-w-md text-sm text-slate-500">O que a pessoa informa antes de gerar o relatório, como um período ou um departamento.</p>
      </div>
    )
  }

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    const from = cards.findIndex((card) => cardId(card) === active.id)
    const to = cards.findIndex((card) => cardId(card) === over.id)
    if (from < 0 || to < 0) return
    const next = [...cards]
    const [moved] = next.splice(from, 1)
    if (moved) next.splice(to, 0, moved)
    ctx.onChange(orderParameters(ctx.definition, next.flatMap((card) => card.keys)))
  }

  return (
    <section aria-label="Parâmetros de entrada" className="flex flex-col gap-2">
      <div className="rounded-lg border border-slate-200 bg-white">
        <div aria-hidden className={cn(ROW, 'border-b border-slate-200 px-3 py-2 text-xs font-medium text-slate-500')}>
          <span />
          <span>Nome na tela</span>
          <span className="px-2">Filtra</span>
          <span className="px-2">Campo</span>
          <span title="A pessoa pode informar vários valores, separados por vírgula (ex.: várias matrículas).">Vários valores</span>
          <span>Obrigatório</span>
          <span />
        </div>
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
          <SortableContext items={cards.map(cardId)} strategy={verticalListSortingStrategy}>
            <ul>
              {cards.map((card) => (
                <ParameterRow key={cardId(card)} ctx={ctx} card={card} />
              ))}
            </ul>
          </SortableContext>
        </DndContext>
      </div>
    </section>
  )
}
