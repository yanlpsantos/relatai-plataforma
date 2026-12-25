import { cn } from '@/lib/utils'

/** Aparência da tabela (as mesmas poucas opções no editor e no relatório pronto). */
export interface TableStyle {
  lines?: 'rows' | 'grid' | 'none'
  striped?: boolean
  compact?: boolean
}

/**
 * Classes de cada parte da tabela para uma aparência: a folha de desenho e a pronta usam as mesmas.
 * `fixed`: colunas com largura definida — o texto quebra dentro da coluna (até no meio de uma
 * palavra longa) em vez de passar por cima da vizinha.
 */
export function tableLook(style: TableStyle | undefined, fixed: boolean) {
  const lines = style?.lines ?? 'rows'
  const grid = lines === 'grid'
  const pad = style?.compact ? 'px-1 py-0.5' : 'px-1.5 py-1'
  const wrap = fixed && '[overflow-wrap:anywhere]'
  return {
    table: cn('w-full border-collapse', style?.compact ? 'text-[10px] leading-tight' : 'text-xs', fixed && 'table-fixed'),
    head: cn(style?.compact ? 'px-1 py-1' : 'px-1.5 py-1.5', grid ? 'border border-slate-300 bg-slate-900/[0.03]' : 'border-b-2 border-slate-300', wrap),
    cell: cn(pad, grid && 'border border-slate-300', wrap),
    /** Números e valores não quebram quando a coluna cresce com o conteúdo. */
    nowrap: fixed ? '' : 'whitespace-nowrap',
    /** `stripe`: posição da linha entre as linhas do mesmo grupo (zebrado recomeça em cada grupo). */
    row: (stripe: number) => cn(lines === 'rows' && 'border-b border-slate-100', style?.striped && stripe % 2 === 1 && 'bg-slate-900/[0.03]'),
    group: cn(grid ? 'border border-slate-300' : lines === 'rows' && 'border-b border-slate-200'),
    total: cn(pad, grid && 'border border-slate-300'),
  }
}

export const LINE_LABELS: Record<NonNullable<TableStyle['lines']>, string> = {
  rows: 'Entre as linhas',
  grid: 'Grade (todas as bordas)',
  none: 'Sem linhas (só abaixo do cabeçalho)',
}
