import { Tag, type TagTint } from '@/components/ui/tag'

import type { DataSourceStatus } from './types'

const STYLES: Record<DataSourceStatus, { label: string; tint: TagTint }> = {
  ok: { label: 'Conectado', tint: 'green' },
  error: { label: 'Falha na conexão', tint: 'red' },
  untested: { label: 'Não testado', tint: 'gray' },
}

export function StatusBadge({ status }: { status: DataSourceStatus }) {
  const style = STYLES[status]
  return <Tag tint={style.tint}>{style.label}</Tag>
}
