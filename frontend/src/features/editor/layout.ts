/**
 * Blocos da folha (títulos, textos, imagens, fichas, quebras, número da página) e a página
 * (orientação, margens). Cada função devolve um documento novo.
 */

import { type Block, type Definition, FONT_SIZE_DEFAULT, type Inline, type Output, type Watermark, mainDataset } from './definition'

export type Area = 'header' | 'body' | 'footer'

/** Onde está um bloco: área e posição; `child` = posição dentro de uma ficha. */
export interface BlockRef {
  area: Area
  index: number
  child?: number
}

export type NewBlockKind = 'paragraph' | 'heading' | 'image' | 'chart' | 'page_break' | 'page_number' | 'record_section'

const clone = <T>(value: T): T => structuredClone(value)

export const AREA_LABELS: Record<Area, string> = {
  header: 'Cabeçalho',
  body: 'Corpo',
  footer: 'Rodapé',
}

/** O que dá para incluir em cada lugar (as mesmas regras da API). */
export function kindsFor(area: Area, inSection: boolean): NewBlockKind[] {
  if (inSection) return ['heading', 'paragraph', 'page_break']
  if (area === 'body') return ['heading', 'paragraph', 'image', 'chart', 'record_section', 'page_break']
  return ['paragraph', 'heading', 'image', 'page_number']
}

export const KIND_LABELS: Record<NewBlockKind, string> = {
  heading: 'Título',
  paragraph: 'Texto',
  image: 'Imagem (logo)',
  chart: 'Gráfico',
  page_break: 'Quebra de página',
  page_number: 'Número da página',
  record_section: 'Ficha por registro',
}

export function getBlock(definition: Definition, ref: BlockRef): Block | undefined {
  const block = definition.layout[ref.area][ref.index]
  if (ref.child === undefined) return block
  return block?.type === 'record_section' ? block.content[ref.child] : undefined
}

/** Lista onde o bloco mora (a área, ou o conteúdo da ficha) — dentro de `next`, que é mutável. */
function container(next: Definition, ref: Pick<BlockRef, 'area' | 'index'> & { child?: number }): Block[] {
  if (ref.child === undefined) return next.layout[ref.area]
  const section = next.layout[ref.area][ref.index]
  if (section?.type !== 'record_section') throw new Error('Não é uma ficha')
  return section.content as Block[]
}

export function replaceBlock(definition: Definition, ref: BlockRef, block: Block): Definition {
  const next = clone(definition)
  const list = container(next, ref)
  const position = ref.child ?? ref.index
  if (!list[position]) return definition
  list[position] = block
  return next
}

/** Bloco novo depois de `after` (ou no fim). `section`: dentro da ficha nessa posição do corpo. */
export function insertBlock(
  definition: Definition,
  area: Area,
  block: Block,
  after: number | null,
  section?: number,
): { definition: Definition; ref: BlockRef } {
  const next = clone(definition)
  const list = section === undefined ? next.layout[area] : container(next, { area, index: section, child: 0 })
  const position = after === null ? list.length : after + 1
  list.splice(position, 0, block)
  const ref = section === undefined ? { area, index: position } : { area, index: section, child: position }
  return { definition: next, ref }
}

export function canRemove(definition: Definition, ref: BlockRef): boolean {
  const block = getBlock(definition, ref)
  if (!block || block.type === 'data_table') return false // a tabela é o coração do relatório
  if (ref.child !== undefined) {
    const section = definition.layout[ref.area][ref.index]
    return section?.type === 'record_section' && section.content.length > 1
  }
  return true
}

export function removeBlock(definition: Definition, ref: BlockRef): Definition {
  if (!canRemove(definition, ref)) return definition
  const next = clone(definition)
  container(next, ref).splice(ref.child ?? ref.index, 1)
  return next
}

export function moveBlock(definition: Definition, ref: BlockRef, delta: -1 | 1): { definition: Definition; ref: BlockRef } {
  const next = clone(definition)
  const list = container(next, ref)
  const position = ref.child ?? ref.index
  const target = position + delta
  if (target < 0 || target >= list.length) return { definition, ref }
  const [block] = list.splice(position, 1)
  if (block) list.splice(target, 0, block)
  return { definition: next, ref: ref.child === undefined ? { ...ref, index: target } : { ...ref, child: target } }
}

/** Blocos novos já prontos para a API (ficha começa com o primeiro campo do conjunto). */
export function newBlock(definition: Definition, kind: Exclude<NewBlockKind, 'image' | 'chart'>): Block {
  switch (kind) {
    case 'paragraph':
      return { type: 'paragraph', content: [] }
    case 'heading':
      return { type: 'heading', level: 2, content: [] }
    case 'page_break':
      return { type: 'page_break' }
    case 'page_number':
      return { type: 'page_number', align: 'right' }
    case 'record_section': {
      const dataset = mainDataset(definition)
      const first = dataset.fields[0]
      const title: Inline[] = first ? [{ type: 'field', dataset: dataset.key, key: first.key }] : []
      return {
        type: 'record_section',
        dataset: dataset.key,
        content: [
          { type: 'heading', level: 2, content: title },
          { type: 'paragraph', content: [] },
        ],
      }
    }
  }
}

// --- Página ---------------------------------------------------------------------------------------

export type Margins = [number, number, number, number]

export const MARGIN_PRESETS: { id: string; label: string; margins: Margins }[] = [
  { id: 'normal', label: 'Normais (2 cm em cima e embaixo, 1,5 cm dos lados)', margins: [20, 15, 20, 15] },
  { id: 'narrow', label: 'Estreitas (1 cm)', margins: [10, 10, 10, 10] },
  { id: 'wide', label: 'Largas (2,5 cm)', margins: [25, 25, 25, 25] },
]

export function setPage(
  definition: Definition,
  patch: {
    orientation?: 'portrait' | 'landscape'
    margins_mm?: Margins
    watermark?: Watermark | null
    font_size?: number
    output?: Output
  },
): Definition {
  const next = clone(definition)
  Object.assign(next.page, patch)
  // Os valores padrão não ficam guardados (o documento continua igual ao de antes).
  if (next.page.font_size === FONT_SIZE_DEFAULT) delete next.page.font_size
  if (next.page.output === 'a4') delete next.page.output
  // Sem marca d’água: a chave sai do documento (não fica `null` guardado).
  if (!next.page.watermark) delete next.page.watermark
  return next
}

/** Quanto a marca d’água aparece. */
export const WATERMARK_OPACITIES = [
  { value: 8, label: 'Bem clarinha' },
  { value: 15, label: 'Clara' },
  { value: 25, label: 'Média' },
  { value: 40, label: 'Forte' },
]
/** Tamanho da marca d’água (da largura útil da página). */
export const WATERMARK_WIDTHS = [
  { value: 30, label: 'Pequena' },
  { value: 60, label: 'Média' },
  { value: 90, label: 'Grande' },
]
