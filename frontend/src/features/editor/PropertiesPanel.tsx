import { ArrowLeft, ArrowRight, Calculator, ChevronRight, FileCog, Trash2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import type { TableSummary } from '@/features/catalog/types'
import { cn } from '@/lib/utils'

import {
  type DataTableBlock,
  type Definition,
  type Format,
  moveColumn,
  removeColumn,
  renameColumn,
} from './definition'
import { type ColumnAlign, changeWidth, currentWidths, setColumnAlign } from './appearance'
import { BlockPanel, PageSettings } from './BlockPanel'
import { DatabaseTablesButton } from './DatabaseTables'
import { TableName } from './TableName'
import { type BlockRef, getBlock } from './layout'
import { outputInfo } from './outputs'
import type { Selection } from './selection'
import { columnInfo, type TableLookup } from './resolve'
import { FORMATS_BY_TYPE, FORMAT_LABELS, setColumnFormat, setHighlights } from './table'
import { Highlights } from './Highlights'
import { asFieldType } from './filters'
import { type TableContext, TablePanel } from './TablePanel'

export interface Meta {
  /** Como a pessoa digitou ("001"); conferido ao salvar. */
  code: string
  name: string
  description: string
  /** Pasta do relatório (subcategoria, ou categoria sem subcategorias). */
  category_id: string | null
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-4">
      <h2 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</h2>
      {children}
    </section>
  )
}

/** “Configurações da página”: abre a janela com orientação e margens (folha A4). */
function PageButton({ definition, onChange }: { definition: Definition; onChange: (definition: Definition, group?: string) => void }) {
  const [open, setOpen] = useState(false)
  const orientation = definition.page.orientation === 'landscape' ? 'Paisagem' : 'Retrato'
  const letter = definition.page.font_size ? ` · letra ${definition.page.font_size}` : ''
  return (
    <>
      <button
        type="button"
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        className="flex items-center gap-3 rounded-lg border border-slate-200 px-3 py-2.5 text-left outline-none hover:border-brand-300 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <FileCog aria-hidden className="size-5 shrink-0 text-slate-500" />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-medium text-ink">Configurações da página</span>
          <span className="block truncate text-xs text-slate-500">
            {definition.page.output === 'excel' ? 'Planilha do Excel' : `A4 · ${orientation}`}
            {letter}
            {definition.page.output !== 'excel' && definition.page.watermark ? ' · marca d’água' : ''}
          </span>
        </span>
        <ChevronRight aria-hidden className="size-4 shrink-0 text-slate-400" />
      </button>
      {open && (
        <Dialog title="Configurações da página" onClose={() => setOpen(false)}>
          <PageSettings definition={definition} onChange={onChange} />
          <Button className="self-end" onClick={() => setOpen(false)}>
            Pronto
          </Button>
        </Dialog>
      )}
    </>
  )
}

export function PropertiesPanel({
  definition,
  selection,
  lookup,
  meta,
  sourceId,
  sourceName,
  onChangeSource,
  rootTable,
  rootLabel,
  onChooseRoot,
  onChange,
  onMeta,
  onSelect,
  tableCtx,
  onEditCalc,
  onChangeImage,
}: {
  definition: Definition
  selection: Selection
  lookup: TableLookup
  meta: Meta
  /** O banco do relatório (vazio enquanto não foi escolhido). */
  sourceId: string
  sourceName: string
  /** Nulo com um banco só (não há o que trocar). */
  onChangeSource: (() => void) | null
  rootTable: TableSummary | undefined
  rootLabel: string
  onChooseRoot: () => void
  onChange: (definition: Definition, group?: string) => void
  onMeta: (meta: Meta) => void
  onSelect: (selection: Selection) => void
  /** Nulo enquanto o catálogo carrega (ou se a tabela principal saiu dele). */
  tableCtx: TableContext | null
  onEditCalc: (key: string) => void
  onChangeImage: (ref: BlockRef) => void
}) {
  if (selection.kind === 'column') {
    const table = definition.layout.body[selection.block] as DataTableBlock | undefined
    const index = table?.columns.findIndex((c) => c.key === selection.key) ?? -1
    const column = table?.columns[index]
    if (!table || !column) return null
    const info = columnInfo(definition, column, lookup)
    const output = outputInfo(definition, column.key, lookup)
    const formats = output?.type ? FORMATS_BY_TYPE[output.type] : []
    const last = table.columns.length - 1
    return (
      <Section title="Coluna">
        <FormField label="Título da coluna" hint={`Em branco, usa “${info.defaultTitle}”.`}>
          <Input
            value={column.title ?? ''}
            placeholder={info.defaultTitle}
            maxLength={120}
            onChange={(e) =>
              onChange(renameColumn(definition, selection.block, column.key, e.target.value), `title:${column.key}`)
            }
          />
        </FormField>
        {formats.length > 1 && (
          <FormField label="Formato" hint="Como o valor aparece no relatório.">
            <Select
              value={column.format ?? ''}
              onChange={(e) => onChange(setColumnFormat(definition, selection.block, column.key, (e.target.value || null) as Format | null))}
            >
              <option value="">Automático ({FORMAT_LABELS[formats[0] ?? 'text']})</option>
              {formats.map((format) => (
                <option key={format} value={format}>
                  {FORMAT_LABELS[format]}
                </option>
              ))}
            </Select>
          </FormField>
        )}
        <FormField label="Alinhamento">
          <Select
            value={column.align ?? ''}
            onChange={(e) => onChange(setColumnAlign(definition, selection.block, column.key, (e.target.value || null) as ColumnAlign | null))}
          >
            <option value="">Automático (números à direita)</option>
            <option value="left">À esquerda</option>
            <option value="center">No centro</option>
            <option value="right">À direita</option>
          </Select>
        </FormField>
        {output?.type && (
          <Highlights
            type={asFieldType(output.type)}
            value={column.highlights ?? []}
            onChange={(rules) => onChange(setHighlights(definition, selection.block, column.key, rules), `highlight:${column.key}`)}
          />
        )}
        {table.columns.length > 1 && (
          <div className="flex flex-col gap-1.5 text-sm">
            <span className="font-medium text-slate-700">Largura</span>
            <span className="text-slate-600">
              {column.width_pct != null ? `${column.width_pct}% da largura da tabela` : 'Automática, pelo conteúdo'}
            </span>
            <div className="flex gap-2" role="group" aria-label="Largura da coluna">
              {[
                { label: 'Mais estreita', delta: -2 },
                { label: 'Mais larga', delta: 2 },
              ].map(({ label, delta }) => (
                <Button
                  key={label}
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    onChange(changeWidth(definition, selection.block, index, delta, currentWidths(table, selection.block)), `width:${selection.block}`)
                  }
                >
                  {label}
                </Button>
              ))}
            </div>
          </div>
        )}
        {output?.calculated ? (
          <div className="flex flex-col gap-1.5 text-sm">
            <span className="font-medium text-slate-700">Como é calculado</span>
            {output.formula && (
              <p className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-2 text-slate-700" aria-label="Conta do cálculo">
                <span className="font-medium text-ink">{column.title || output.label}</span> = {output.formula}
              </p>
            )}
            {output.spec ? (
              <Button variant="secondary" size="sm" className="self-start" onClick={() => onEditCalc(column.key)}>
                <Calculator aria-hidden className="size-3.5" /> Editar cálculo
              </Button>
            ) : (
              <span className="text-slate-600">Feito fora do editor; continua valendo.</span>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-slate-700">De onde vem</span>
            <span className="text-slate-600">{info.origin.join(' › ')}</span>
          </div>
        )}
        <div className="flex gap-2" role="group" aria-label="Posição da coluna">
          <Button
            variant="secondary"
            size="sm"
            disabled={index === 0}
            onClick={() => onChange(moveColumn(definition, selection.block, index, index - 1))}
          >
            <ArrowLeft aria-hidden className="size-3.5" /> <span className="sr-only">Mover para a </span>Esquerda
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={index === last}
            onClick={() => onChange(moveColumn(definition, selection.block, index, index + 1))}
          >
            <span className="sr-only">Mover para a </span>Direita <ArrowRight aria-hidden className="size-3.5" />
          </Button>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="self-start text-red-700 hover:bg-red-50"
          onClick={() => {
            onChange(removeColumn(definition, selection.block, column.key))
            onSelect({ kind: 'table', block: selection.block })
          }}
        >
          <Trash2 aria-hidden className="size-3.5" /> Remover coluna
        </Button>
      </Section>
    )
  }

  if (selection.kind === 'table') {
    return (
      <Section title="Tabela">
        {tableCtx ? (
          <TablePanel ctx={tableCtx} block={selection.block} rootLabel={rootLabel} />
        ) : (
          <p className="text-sm text-slate-600">Carregando os campos…</p>
        )}
      </Section>
    )
  }

  if (selection.kind === 'block') {
    const block = getBlock(definition, selection.ref)
    const titles: Record<string, string> = {
      heading: 'Título',
      paragraph: 'Texto',
      image: 'Imagem',
      record_section: 'Ficha por registro',
      page_number: 'Número da página',
      page_break: 'Quebra de página',
    }
    return (
      <Section title={titles[block?.type ?? ''] ?? 'Bloco'}>
        <BlockPanel definition={definition} refTo={selection.ref} onChange={onChange} onChangeImage={() => onChangeImage(selection.ref)} />
      </Section>
    )
  }

  return (
    // Código e pasta não mudam aqui: o relatório é criado (ou movido, pela lista) na pasta certa.
    <Section title="Relatório">
      <FormField label="Nome do relatório" hint="É o nome que aparece na lista de relatórios.">
        <Input value={meta.name} maxLength={120} onChange={(e) => onMeta({ ...meta, name: e.target.value })} />
      </FormField>
      <FormField label="Descrição (opcional)">
        <Input value={meta.description} maxLength={500} onChange={(e) => onMeta({ ...meta, description: e.target.value })} />
      </FormField>
      <div className="flex flex-col gap-1.5">
        <span className="text-sm font-medium text-slate-700">Banco de dados</span>
        <div className="flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate text-sm text-ink">{sourceName}</span>
          {onChangeSource && (
            <Button variant="secondary" size="sm" onClick={onChangeSource} aria-label="Trocar o banco de dados">
              Trocar…
            </Button>
          )}
        </div>
        {sourceId && <DatabaseTablesButton sourceId={sourceId} sourceName={sourceName} />}
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="text-sm font-medium text-slate-700">Tabela base (principal)</span>
        <div className="flex items-center gap-2">
          {rootTable ? (
            <TableName table={rootTable} className="flex-1 text-sm" />
          ) : (
            <span className={cn('min-w-0 flex-1 truncate text-sm', rootLabel ? 'text-ink' : 'text-slate-500 italic')}>
              {rootLabel || 'Nenhuma escolhida'}
            </span>
          )}
          <Button
            variant={rootLabel ? 'secondary' : 'primary'}
            size="sm"
            onClick={onChooseRoot}
            aria-label={rootLabel ? 'Trocar a tabela base' : 'Escolher a tabela base'}
          >
            {rootLabel ? 'Trocar…' : 'Escolher…'}
          </Button>
        </div>
      </div>
      <PageButton definition={definition} onChange={onChange} />
    </Section>
  )
}
