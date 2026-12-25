import { ArrowLeft, KeyRound, Pencil } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { PageHeader } from '@/components/ui/page'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card } from '@/components/ui/card'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { cn } from '@/lib/utils'

import { useCatalogTable } from './hooks'
import { LOGICAL_TYPE_LABELS, plural, shownName } from './labels'
import { TableEditor } from './TableEditor'
import { LinksSection } from './LinksSection'
import type { Column } from './types'

function Badge({ tone = 'slate', children }: { tone?: 'slate' | 'amber'; children: ReactNode }) {
  return (
    <span
      className={cn(
        'rounded-full px-2 py-0.5 text-[11px] font-medium',
        tone === 'amber' ? 'bg-amber-50 text-amber-800' : 'bg-slate-100 text-slate-600',
      )}
    >
      {children}
    </span>
  )
}

function ColumnRow({ column }: { column: Column }) {
  return (
    <tr className={cn('align-top', (column.removed || !column.enabled) && 'opacity-60')}>
      <td className="px-4 py-3">
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-medium break-all text-ink">{shownName(column)}</span>
          {column.primary_key && (
            <span className="inline-flex items-center gap-1 text-xs text-brand-700">
              <KeyRound aria-hidden className="size-3.5" /> Chave
            </span>
          )}
          {!column.enabled && <Badge>Escondido</Badge>}
          {column.removed && <Badge tone="amber">Não existe mais no banco</Badge>}
        </span>
        {column.label && <span className="block font-mono text-xs break-all text-slate-500">{column.name}</span>}
        {column.description && <span className="mt-0.5 block text-slate-500">{column.description}</span>}
      </td>
      <td className="px-4 py-3 sm:whitespace-nowrap">
        <span className="block text-ink">{LOGICAL_TYPE_LABELS[column.logical_type]}</span>
        <span className="block font-mono text-xs whitespace-nowrap text-slate-500">{column.data_type}</span>
        {/* No celular a coluna "Obrigatório" some; a informação vem aqui embaixo. */}
        <span className="mt-1 block text-xs text-slate-500 sm:hidden">{column.nullable ? 'Opcional' : 'Obrigatório'}</span>
      </td>
      <td className="hidden px-4 py-3 whitespace-nowrap text-slate-600 sm:table-cell">{column.nullable ? 'Não' : 'Sim'}</td>
    </tr>
  )
}

export function CatalogTablePage() {
  const { id = '', tableId = '' } = useParams()
  // Outra tabela = tela nova (sai do modo de edição, some o "Alterações salvas").
  return <TablePage key={tableId} sourceId={id} tableId={tableId} />
}

function TablePage({ sourceId: id, tableId }: { sourceId: string; tableId: string }) {
  const table = useCatalogTable(id, tableId)
  const canManage = useCan('datasource:manage')
  const [editing, setEditing] = useState(false)
  const [saved, setSaved] = useState(false)

  if (table.isPending) {
    return (
      <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Carregando…
      </div>
    )
  }
  if (table.isError) return <Alert variant="error">{authErrorMessage(table.error)}</Alert>

  const t = table.data
  const present = t.columns.filter((c) => !c.removed).length

  const header = (
    <PageHeader
      title={
        <span className="flex flex-wrap items-center gap-2">
          <span className="break-all">{editing ? `Editar ${shownName(t)}` : shownName(t)}</span>
          {!editing && t.kind === 'view' && <Badge>Visão</Badge>}
          {!editing && !t.enabled && <Badge>Escondida</Badge>}
          {!editing && t.removed && <Badge tone="amber">Não existe mais no banco</Badge>}
        </span>
      }
      subtitle={
        <>
          <span className="font-mono text-[0.9375rem]">{t.name}</span> · área {t.schema_name} · {plural(present, 'campo', 'campos')}
          {!editing && t.description && <span className="mt-2 block">{t.description}</span>}
        </>
      }
      actions={
        <>
          <Link to={`/fontes/${id}/tabelas`} className={buttonVariants({ variant: 'ghost' })}>
            <ArrowLeft aria-hidden className="size-4" /> Todas as tabelas
          </Link>
          {canManage && !editing && !t.removed && (
            <Button
              variant="secondary"
              onClick={() => {
                setSaved(false)
                setEditing(true)
              }}
            >
              <Pencil aria-hidden className="size-4" /> Editar nomes e campos
            </Button>
          )}
        </>
      }
    />
  )

  if (editing) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <TableEditor
          sourceId={id}
          table={t}
          onDone={(didSave) => {
            setEditing(false)
            setSaved(didSave)
            window.scrollTo({ top: 0 }) // o aviso de "salvo" fica no topo
          }}
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {header}
      {saved && <Alert variant="success">Alterações salvas.</Alert>}

      <Card className="overflow-hidden">
        <h2 className="border-b border-slate-100 px-4 py-3 font-semibold">Campos</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-sunken text-xs text-slate-500">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">Campo</th>
                <th scope="col" className="px-4 py-2 font-medium">Tipo</th>
                <th scope="col" className="hidden px-4 py-2 font-medium sm:table-cell">
                  Obrigatório
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {t.columns.map((column) => (
                <ColumnRow key={column.name} column={column} />
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <LinksSection sourceId={id} table={t} canManage={canManage} />
    </div>
  )
}
