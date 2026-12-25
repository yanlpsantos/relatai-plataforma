import { ImageIcon } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { useDatabaseLogos } from '@/features/catalog/hooks'

import { CHART_KINDS, CHART_ORDERS, MAX_CHART_ITEMS, chartValues } from './charts'
import { type Align, type ChartKind, type ChartOrder, type Definition, FONT_SIZE_DEFAULT, FONT_SIZES, type Output, type Watermark } from './definition'
import { type BlockRef, MARGIN_PRESETS, type Margins, WATERMARK_OPACITIES, WATERMARK_WIDTHS, getBlock, replaceBlock, setPage } from './layout'

const IMAGE_WIDTHS = [10, 15, 20, 25, 30, 40, 50, 60, 75, 100]

/** Opções do bloco selecionado (a formatação dos textos fica na barra acima do texto). */
export function BlockPanel({
  definition,
  refTo,
  onChange,
  onChangeImage,
}: {
  definition: Definition
  refTo: BlockRef
  onChange: (definition: Definition, group?: string) => void
  onChangeImage: () => void
}) {
  const block = getBlock(definition, refTo)
  if (!block) return null
  const update = (next: typeof block, group?: string) => onChange(replaceBlock(definition, refTo, next), group)

  switch (block.type) {
    case 'heading':
    case 'paragraph':
      return (
        <p className="text-sm text-slate-600">
          Use a barra acima do texto para negrito, alinhamento e para inserir valores (data de emissão, respostas às
          perguntas, totais{refTo.child !== undefined ? ', campos do registro' : ''}). Enter cria um texto novo embaixo;
          Shift+Enter quebra a linha.
        </p>
      )
    case 'image':
      return (
        <div className="flex flex-col gap-4">
          <FormField label="Largura" hint="Em relação à largura útil da página.">
            <Select value={block.width_pct ?? 30} onChange={(e) => update({ ...block, width_pct: Number(e.target.value) })}>
              {IMAGE_WIDTHS.map((width) => (
                <option key={width} value={width}>
                  {width}%
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Posição">
            <Select value={block.align ?? 'left'} onChange={(e) => update({ ...block, align: e.target.value as 'left' | 'center' | 'right' })}>
              <option value="left">À esquerda</option>
              <option value="center">No centro</option>
              <option value="right">À direita</option>
            </Select>
          </FormField>
          <FormField label="Descrição (opcional)" hint="Lida por quem usa leitor de tela. Ex.: Logo da empresa.">
            <Input value={block.alt ?? ''} maxLength={120} onChange={(e) => update({ ...block, alt: e.target.value.trimStart() || null }, `alt:${refTo.area}:${refTo.index}`)} />
          </FormField>
          <Button variant="secondary" size="sm" className="self-start" onClick={onChangeImage}>
            <ImageIcon aria-hidden className="size-3.5" /> Trocar imagem
          </Button>
        </div>
      )
    case 'chart': {
      const values = chartValues(definition)
      return (
        <div className="flex flex-col gap-4">
          <FormField label="Tipo de gráfico">
            <Select value={block.kind ?? 'column'} onChange={(e) => update({ ...block, kind: e.target.value as ChartKind })}>
              {CHART_KINDS.map(({ kind, label }) => (
                <option key={kind} value={kind}>
                  {label}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Valor de cada grupo" hint="Os totais por grupo da tabela. Para outro valor, inclua um total em cada grupo.">
            <Select value={block.value} onChange={(e) => update({ ...block, value: e.target.value })}>
              {values.some((v) => v.key === block.value) ? null : <option value={block.value}>{block.value}</option>}
              {values.map(({ key, label }) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Título (opcional)">
            <Input
              value={block.title ?? ''}
              maxLength={120}
              onChange={(e) => update({ ...block, title: e.target.value.trimStart() || null }, `chart-title:${refTo.index}`)}
            />
          </FormField>
          <FormField label="Ordem">
            <Select value={block.order ?? 'group'} onChange={(e) => update({ ...block, order: e.target.value as ChartOrder })}>
              {CHART_ORDERS.map(({ order, label }) => (
                <option key={order} value={order}>
                  {label}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Só os primeiros" hint={`Vazio: todos os grupos (até ${MAX_CHART_ITEMS}).`}>
            <Input
              type="number"
              min={1}
              max={MAX_CHART_ITEMS}
              value={block.top ?? ''}
              onChange={(e) => {
                const top = Math.min(Math.floor(Number(e.target.value)), MAX_CHART_ITEMS)
                update({ ...block, top: top >= 1 ? top : null }, `chart-top:${refTo.index}`)
              }}
            />
          </FormField>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={block.show_values ?? true}
              onChange={(e) => update({ ...block, show_values: e.target.checked })}
              className="size-4 accent-brand-700"
            />
            Mostrar os números no gráfico
          </label>
        </div>
      )
    }
    case 'record_section':
      return (
        <div className="flex flex-col gap-3 text-sm text-slate-600">
          <p>
            O conteúdo da ficha se repete para cada registro. Nos textos dela dá para inserir os campos do registro (nome,
            cargo, admissão…).
          </p>
          <label className="flex items-center gap-2 text-slate-700">
            <input
              type="checkbox"
              checked={block.page_break_between ?? false}
              onChange={(e) => update({ ...block, page_break_between: e.target.checked })}
              className="size-4 accent-brand-700"
            />
            Uma ficha por página
          </label>
        </div>
      )
    case 'page_number':
      return (
        <FormField label="Posição" hint="A numeração (“Página 2 de 5”) aparece no documento para impressão.">
          <Select value={block.align ?? 'right'} onChange={(e) => update({ ...block, align: e.target.value as Align })}>
            <option value="left">À esquerda</option>
            <option value="center">No centro</option>
            <option value="right">À direita</option>
          </Select>
        </FormField>
      )
    case 'page_break':
      return <p className="text-sm text-slate-600">O que vem depois começa numa página nova (no documento para impressão).</p>
    default:
      return null
  }
}

const presetOf = (margins: number[]) => MARGIN_PRESETS.find((p) => p.margins.every((m, i) => m === margins[i]))?.id ?? 'custom'

/** Página: formato (folha A4 ou planilha), tamanho da letra, orientação e margens. */
export function PageSettings({ definition, onChange }: { definition: Definition; onChange: (definition: Definition, group?: string) => void }) {
  const margins = definition.page.margins_mm as Margins
  const [custom, setCustom] = useState(() => presetOf(margins) === 'custom')
  const preset = custom ? 'custom' : presetOf(margins)
  const sides = ['Em cima', 'À direita', 'Embaixo', 'À esquerda']
  const output = definition.page.output ?? 'a4'
  const fontSize = definition.page.font_size ?? FONT_SIZE_DEFAULT
  const sizes = FONT_SIZES.includes(fontSize) ? FONT_SIZES : [...FONT_SIZES, fontSize].sort((a, b) => a - b)
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-[minmax(0,1fr)_7rem] gap-2">
        <FormField label="Formato">
          <Select value={output} onChange={(e) => onChange(setPage(definition, { output: e.target.value as Output }))}>
            <option value="a4">Folha A4</option>
            <option value="excel">Planilha do Excel</option>
          </Select>
        </FormField>
        <FormField label="Tamanho da letra">
          <Select value={fontSize} onChange={(e) => onChange(setPage(definition, { font_size: Number(e.target.value) }))}>
            {sizes.map((size) => (
              <option key={size} value={size}>
                {size === FONT_SIZE_DEFAULT ? `${size} (padrão)` : size}
              </option>
            ))}
          </Select>
        </FormField>
      </div>
      {output === 'excel' ? (
        <p className="text-xs text-slate-500">
          Na planilha não há folha: a tabela aparece numa grade com rolagem e o arquivo principal é o Excel.
        </p>
      ) : (
        <>
          <FormField label="Orientação">
            <Select value={definition.page.orientation} onChange={(e) => onChange(setPage(definition, { orientation: e.target.value as 'portrait' | 'landscape' }))}>
              <option value="portrait">Retrato (em pé)</option>
              <option value="landscape">Paisagem (deitada) — boa para tabelas largas</option>
            </Select>
          </FormField>
          <FormField label="Margens">
            <Select
              value={preset}
              onChange={(e) => {
                const chosen = MARGIN_PRESETS.find((p) => p.id === e.target.value)
                setCustom(!chosen)
                if (chosen) onChange(setPage(definition, { margins_mm: chosen.margins }))
              }}
            >
              {MARGIN_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
              <option value="custom">Personalizadas</option>
            </Select>
          </FormField>
          {preset === 'custom' && (
            <div className="grid grid-cols-2 gap-2">
              {sides.map((side, index) => (
                <FormField key={side} label={`${side} (mm)`}>
                  <Input
                    type="number"
                    min={0}
                    max={50}
                    value={margins[index] ?? 0}
                    onChange={(e) => {
                      const value = Math.max(0, Math.min(50, Number(e.target.value) || 0))
                      const next = [...margins] as Margins
                      next[index] = value
                      onChange(setPage(definition, { margins_mm: next }), 'margins')
                    }}
                  />
                </FormField>
              ))}
            </div>
          )}
          <WatermarkSettings definition={definition} onChange={onChange} />
        </>
      )}
    </div>
  )
}

/** Marca d’água: a logo da empresa clarinha no centro de todas as páginas. A logo vem do banco do
 * relatório: o RelatAI acha e busca sozinho, uma por empresa. */
function WatermarkSettings({ definition, onChange }: { definition: Definition; onChange: (definition: Definition, group?: string) => void }) {
  const found = useDatabaseLogos(definition.data.datasets[0]?.source_id ?? null)
  const logos = found.data?.logos ?? []
  const logoId = logos[0]?.image_id ?? null
  const mark = definition.page.watermark ?? null
  const set = (patch: Partial<Watermark>) => mark && onChange(setPage(definition, { watermark: { ...mark, ...patch } }))
  return (
    <fieldset className="flex flex-col gap-3 border-t border-slate-100 pt-3">
      <legend className="sr-only">Marca d’água</legend>
      <label className="flex items-center gap-2 text-sm font-medium text-ink">
        <input
          type="checkbox"
          checked={Boolean(mark)}
          disabled={!mark && !logoId}
          onChange={(e) =>
            onChange(setPage(definition, { watermark: e.target.checked && logoId ? { image_id: logoId, opacity_pct: 15, width_pct: 60 } : null }))
          }
          className="size-4 accent-brand-700"
        />
        Logo da empresa como marca d’água
      </label>
      {!mark && !logoId && found.isFetching && <p className="text-xs text-slate-500">Buscando a logo no banco…</p>}
      {!mark && !logoId && !found.isFetching && (
        <p className="text-xs text-slate-500">
          {found.data?.origin
            ? `Não consegui obter a logo em ${found.data.origin}${found.data.problem ? `: ${found.data.problem}` : ''}.`
            : 'Este banco não tem uma tabela com a logo da empresa.'}
        </p>
      )}
      {mark && logos.length > 1 && (
        <FormField label="Logo">
          <Select value={mark.image_id} onChange={(e) => set({ image_id: e.target.value })}>
            {!logos.some((item) => item.image_id === mark.image_id) && <option value={mark.image_id}>A escolhida antes</option>}
            {logos.map((item) => (
              <option key={item.key} value={item.image_id}>
                {item.label}
              </option>
            ))}
          </Select>
        </FormField>
      )}
      {mark && (
        <div className="grid grid-cols-2 gap-2">
          <FormField label="Intensidade">
            <Select value={mark.opacity_pct} onChange={(e) => set({ opacity_pct: Number(e.target.value) })}>
              {withCurrent(WATERMARK_OPACITIES, mark.opacity_pct, '%').map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Tamanho">
            <Select value={mark.width_pct} onChange={(e) => set({ width_pct: Number(e.target.value) })}>
              {withCurrent(WATERMARK_WIDTHS, mark.width_pct, '% da largura').map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </FormField>
        </div>
      )}
    </fieldset>
  )
}

/** As opções prontas e, se o valor atual for outro (ex.: pedido ao Copilot), ele também. */
function withCurrent(options: { value: number; label: string }[], current: number, unit: string) {
  return options.some((option) => option.value === current) ? options : [...options, { value: current, label: `${current}${unit}` }].sort((a, b) => a.value - b.value)
}
