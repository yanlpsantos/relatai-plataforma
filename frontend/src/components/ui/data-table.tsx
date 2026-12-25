import type { LucideIcon } from 'lucide-react'
import type { TdHTMLAttributes, ThHTMLAttributes } from 'react'

import { cn } from '@/lib/utils'

/*
 * Tabela no estilo base de dados do visual “Papel”: cabeçalho com ícone, linhas e divisórias
 * verticais finas, linha clara ao passar o mouse. Use em `<table className={TABLE}>`.
 */
export const TABLE = 'w-full border-collapse text-sm'
export const ROW = 'transition-colors hover:bg-slate-50'

export function Th({
  icon: Icon,
  children,
  className,
  ...props
}: ThHTMLAttributes<HTMLTableCellElement> & { icon?: LucideIcon }) {
  return (
    <th
      scope="col"
      className={cn(
        'border-b border-l border-slate-200 px-3 py-2.5 text-left text-[0.8125rem] font-medium whitespace-nowrap text-slate-500 first:border-l-0',
        className,
      )}
      {...props}
    >
      {Icon && <Icon aria-hidden className="mr-1.5 inline size-3.5 align-[-2px]" />}
      {children}
    </th>
  )
}

export function Td({ className, ...props }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn('border-b border-l border-slate-200 px-3 py-3 align-middle first:border-l-0', className)} {...props} />
}
