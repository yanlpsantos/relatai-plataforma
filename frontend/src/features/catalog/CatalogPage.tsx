import { ChevronRight, Eye, RefreshCw, Search, Table2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { PageHeader } from '@/components/ui/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { useDataSource } from '@/features/datasources/hooks'
import { cn } from '@/lib/utils'

import { DiscoveryPanel } from './DiscoveryPanel'
import { DiscoveryResult } from './DiscoveryResult'
import { useCatalog, useUpdateTable } from './hooks'
import { normalize, plural, shownName } from './labels'
import { StudyCard } from './StudyCard'

const SHOWN_TABLES = 300
import type { TableSummary } from './types'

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

function EnabledSwitch({ sourceId, table }: { sourceId: string; table: TableSummary }) {
  const update = useUpdateTable(sourceId, table.id)
  const name = shownName(table)
  return (
    <span className="flex shrink-0 items-center gap-2 pr-4">
      {update.isError && (
        <span role="alert" className="text-xs text-red-700">
          Não foi possível salvar
        </span>
      )}
      <Switch
        checked={table.enabled}
        disabled={update.isPending}
        onChange={(enabled) => update.mutate({ enabled })}
        aria-label={`Usar “${name}” nos relatórios`}
      />
    </span>
  )
}

function TableRow({ sourceId, table, canManage }: { sourceId: string; table: TableSummary; canManage: boolean }) {
  const Icon = table.kind === 'view' ? Eye : Table2
  const name = shownName(table)
  return (
    <li className={cn('flex items-center', (table.removed || !table.enabled) && 'bg-slate-50/60')}>
      <Link
        to={`/fontes/${sourceId}/tabelas/${table.id}`}
        className={cn(
          'group flex min-w-0 flex-1 items-center gap-3 px-4 py-3 outline-none hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:ring-inset',
          (table.removed || !table.enabled) && 'opacity-60',
        )}
      >
        <Icon aria-hidden className="size-4 shrink-0 text-slate-500" />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="truncate font-medium text-ink">{name}</span>
            {table.label && <span className="truncate font-mono text-xs text-slate-500">{table.name}</span>}
            {table.kind === 'view' && <Badge>Visão</Badge>}
            {table.from_ai && <Badge>Sugerido pela IA</Badge>}
            {!table.enabled && <Badge>Escondida</Badge>}
            {table.removed && <Badge tone="amber">Não existe mais no banco</Badge>}
          </span>
          {table.description && <span className="block truncate text-sm text-slate-500">{table.description}</span>}
        </span>
        <span className="hidden shrink-0 text-xs text-slate-500 sm:inline">
          {plural(table.column_count, 'campo', 'campos')}
        </span>
        <ChevronRight aria-hidden className="size-4 shrink-0 text-slate-400 group-hover:text-ink" />
      </Link>
      {canManage && <EnabledSwitch sourceId={sourceId} table={table} />}
    </li>
  )
}

function TableList({ sourceId, tables, canManage }: { sourceId: string; tables: TableSummary[]; canManage: boolean }) {
  const [query, setQuery] = useState('')
  const [showHidden, setShowHidden] = useState(false)
  // Só some da lista o que já estava escondido ao abrir a tela: a linha não some debaixo do dedo.
  const [hiddenAtLoad] = useState(() => new Set(tables.filter((t) => !t.enabled).map((t) => t.id)))
  const hiddenCount = tables.filter((t) => !t.enabled).length
  const needle = normalize(query.trim())
  // Em ordem do nome que a pessoa vê; as que não existem mais no banco vão para o fim.
  const sorted = [...tables].sort(
    (a, b) => Number(a.removed) - Number(b.removed) || shownName(a).localeCompare(shownName(b), 'pt-BR'),
  )
  const visible = sorted.filter(
    (t) =>
      (showHidden || t.enabled || !hiddenAtLoad.has(t.id)) &&
      (!needle || normalize(`${t.label ?? ''} ${t.name} ${t.description ?? ''}`).includes(needle)),
  )
  // Bancos de ERP têm milhares de tabelas: a lista mostra um pedaço e a busca acha o resto.
  const [shownCount, setShownCount] = useState(SHOWN_TABLES)
  const shown = visible.slice(0, shownCount)
  const schemas = [...new Set(tables.map((t) => t.schema_name))]
  const groups = schemas.map((schema) => ({ schema, tables: shown.filter((t) => t.schema_name === schema) }))

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative w-full max-w-md">
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" />
          <Input
            type="search"
            aria-label="Buscar tabela"
            placeholder="Buscar pelo nome ou pela descrição"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="pl-9"
          />
        </div>
        {hiddenCount > 0 && (
          <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-600">
            <input
              type="checkbox"
              checked={showHidden}
              onChange={(e) => setShowHidden(e.target.checked)}
              className="size-4 accent-brand-700"
            />
            Mostrar escondidas ({hiddenCount})
          </label>
        )}
      </div>
      {canManage && (
        <p className="text-xs text-slate-500">
          Desligue as tabelas que não devem aparecer para quem monta relatórios. Nada é apagado.
        </p>
      )}
      {visible.length === 0 ? (
        <p className="text-sm text-slate-500">
          {needle ? `Nenhuma tabela encontrada para “${query}”.` : 'Todas as tabelas estão escondidas.'}
        </p>
      ) : (
        groups
          .filter((group) => group.tables.length > 0)
          .map((group) => (
            <Card key={group.schema} className="overflow-hidden">
              {schemas.length > 1 && (
                <h2 className="border-b border-slate-100 bg-slate-50 px-4 py-2 text-xs font-semibold tracking-wider text-slate-500 uppercase">
                  Área {group.schema} · {plural(group.tables.length, 'tabela', 'tabelas')}
                </h2>
              )}
              <ul className="divide-y divide-slate-100">
                {group.tables.map((table) => (
                  <TableRow key={table.id} sourceId={sourceId} table={table} canManage={canManage} />
                ))}
              </ul>
            </Card>
          ))
      )}
      {visible.length > shown.length && (
        <div className="flex flex-wrap items-center gap-3 text-sm text-slate-500">
          Mostrando {shown.length.toLocaleString('pt-BR')} de {visible.length.toLocaleString('pt-BR')} tabelas: use a
          busca para achar as outras.
          <Button variant="secondary" size="sm" onClick={() => setShownCount((n) => n + SHOWN_TABLES)}>
            Mostrar mais
          </Button>
        </div>
      )}
    </div>
  )
}

export function CatalogPage() {
  const { id = '' } = useParams()
  const canManage = useCan('datasource:manage')
  const source = useDataSource(id)
  const catalog = useCatalog(id)
  const [panelOpen, setPanelOpen] = useState(false)

  if (source.isPending || catalog.isPending) {
    return (
      <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Carregando…
      </div>
    )
  }
  if (source.isError || catalog.isError) {
    return <Alert variant="error">{authErrorMessage(source.error ?? catalog.error)}</Alert>
  }

  const { last_discovery: last, tables } = catalog.data
  // A conexão passou a apontar para outro banco: as tabelas listadas são do anterior.
  const stale = tables.length > 0 && !source.data.discovered_at
  const showPanel = canManage && (panelOpen || tables.length === 0 || stale)

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title={`Tabelas de ${source.data.name}`}
        subtitle={`${source.data.kind_label}, ${source.data.database}`}
        actions={
          canManage &&
          tables.length > 0 &&
          !showPanel && (
            <Button variant="secondary" onClick={() => setPanelOpen(true)}>
              <RefreshCw aria-hidden className="size-4" /> Descobrir de novo
            </Button>
          )
        }
      />

      {stale && (
        <Alert variant="warning">
          O banco de dados desta conexão mudou ({source.data.database}) depois da última descoberta: as tabelas
          abaixo são do banco anterior. Descubra as tabelas de novo.
        </Alert>
      )}

      {showPanel && (
        <DiscoveryPanel
          sourceId={id}
          previousScope={last ?? undefined}
          onCancel={tables.length > 0 && !stale ? () => setPanelOpen(false) : undefined}
        />
      )}

      {last && <DiscoveryResult discovery={last} />}

      {canManage && tables.length > 0 && <StudyCard sourceId={id} />}

      {tables.length > 0 ? (
        <TableList sourceId={id} tables={tables} canManage={canManage} />
      ) : (
        !canManage && (
          <Card className="px-6 py-10 text-center text-sm text-slate-600">
            As tabelas deste banco ainda não foram descobertas. Peça a um administrador do RelatAI.
          </Card>
        )
      )}
    </div>
  )
}
