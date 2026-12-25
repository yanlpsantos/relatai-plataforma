import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { ArrowUpDown, GripVertical, Trash2 } from 'lucide-react'
import type { CSSProperties } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Select } from '@/components/ui/select'
import { cn } from '@/lib/utils'

import { mainDataset } from './definition'
import { outputInfo } from './outputs'
import { DIRECTIONS, MAX_SORT, addSort, removeSort, reorderSort, setSortDir } from './table'
import { KeyPicker, type TableContext } from './TablePanel'

function SortRow({ ctx, index, sortKey, dir }: { ctx: TableContext; index: number; sortKey: string; dir: 'asc' | 'desc' }) {
  const { definition, onChange } = ctx
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id: sortKey })
  const style: CSSProperties = { transform: CSS.Translate.toString(transform), transition }
  const info = outputInfo(definition, sortKey, ctx.lookup)
  const label = info?.label ?? sortKey
  const [asc, desc] = DIRECTIONS[info?.type ?? 'other']
  return (
    <li
      ref={setNodeRef}
      style={style}
      aria-label={`Ordenação ${index + 1}: ${label}`}
      className={cn(
        'grid grid-cols-[1.5rem_1.5rem_minmax(0,1fr)_minmax(0,15.5rem)_2rem] items-center gap-2 border-t border-slate-100 bg-white px-3 py-2 first:border-t-0',
        isDragging && 'relative z-10 shadow-lg',
      )}
    >
      <button
        ref={setActivatorNodeRef}
        type="button"
        aria-label={`Arrastar para reordenar: ${label}`}
        title="Arraste para mudar a ordem"
        {...attributes}
        {...listeners}
        className="flex size-6 cursor-grab items-center justify-center rounded text-slate-400 outline-none hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-brand-500 active:cursor-grabbing"
      >
        <GripVertical aria-hidden className="size-4" />
      </button>
      <span className="text-right text-xs text-slate-400 tabular-nums">{index + 1}º</span>
      <span className="truncate text-sm text-ink">{label}</span>
      <Select aria-label={`Ordem de ${label}`} value={dir} onChange={(e) => onChange(setSortDir(definition, index, e.target.value as 'asc' | 'desc'))} className="h-8">
        <option value="asc">{asc}</option>
        <option value="desc">{desc}</option>
      </Select>
      <button
        type="button"
        aria-label={`Remover ordenação por ${label}`}
        title="Remover"
        onClick={() => onChange(removeSort(definition, index))}
        className="flex size-8 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-slate-100 hover:text-red-700 focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <Trash2 aria-hidden className="size-4" />
      </button>
    </li>
  )
}

/**
 * “Ordenação”: a hierarquia da ordem dos registros — primeiro pelo 1º campo; empatando, pelo 2º, e
 * assim por diante. Arrastar muda a hierarquia.
 */
export function SortDialog({ ctx, onClose }: { ctx: TableContext; onClose: () => void }) {
  const { definition, onChange } = ctx
  const dataset = mainDataset(definition)
  const sort = dataset.sort ?? []
  const grouped = Boolean(dataset.group_by?.length)
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    const keys = sort.map((s) => s.key)
    onChange(reorderSort(definition, keys.indexOf(String(active.id)), keys.indexOf(String(over.id))))
  }

  return (
    <Dialog title="Ordenação" onClose={onClose} size="lg">
      <div className="flex min-h-0 flex-col gap-3 overflow-y-auto">
        {sort.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-slate-300 px-6 py-8 text-center">
            <ArrowUpDown aria-hidden className="size-6 text-slate-400" />
            <p className="font-medium text-ink">Sem ordenação.</p>
            <p className="text-sm text-slate-600">Escolha o primeiro campo; depois, os que desempatam (ex.: empresa e, dentro dela, o colaborador).</p>
          </div>
        ) : (
          <div className="rounded-lg border border-slate-200">
            <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
              <SortableContext items={sort.map((s) => s.key)} strategy={verticalListSortingStrategy}>
                <ol>
                  {sort.map((item, index) => (
                    <SortRow key={item.key} ctx={ctx} index={index} sortKey={item.key} dir={item.dir ?? 'asc'} />
                  ))}
                </ol>
              </SortableContext>
            </DndContext>
          </div>
        )}
        {sort.length < MAX_SORT && (
          <div className="max-w-xs">
            <KeyPicker ctx={ctx} label={sort.length === 0 ? 'Ordenar por' : 'Depois, por'} exclude={sort.map((s) => s.key)} onPick={(target) => onChange(addSort(definition, target))} />
          </div>
        )}
        {grouped && <p className="text-xs text-slate-500">Os grupos (em “Agrupar”, na tabela) vêm antes desta ordem.</p>}
      </div>
      <Button className="self-end" onClick={onClose}>
        Pronto
      </Button>
    </Dialog>
  )
}
