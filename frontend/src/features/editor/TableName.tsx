import { cn } from '@/lib/utils'

/** A tabela como ela é no banco (cad_pes), com a descrição ao lado (Cadastro de colaboradores). */
export function TableName({
  table,
  className,
}: {
  table: { name: string; label: string | null; description: string | null }
  className?: string
}) {
  // Ao lado do nome no banco: o nome amigável ou, sem ele, o comentário da tabela.
  const description = table.label ?? table.description
  return (
    <span className={cn('flex min-w-0 items-baseline gap-2', className)} title={description ? `${table.name} · ${description}` : table.name}>
      <span className="shrink-0 font-mono font-semibold text-ink">{table.name}</span>
      {description && <span className="truncate text-slate-500">{description}</span>}
    </span>
  )
}
