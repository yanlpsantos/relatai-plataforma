import { Activity, Database, Pencil, Plus, RefreshCw, ScanSearch, Server, Table2, UserRound, Clock } from 'lucide-react'
import { Link, useLocation, useNavigate } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { PageHeader, Prop, PropList } from '@/components/ui/page'
import { Spinner } from '@/components/ui/spinner'
import { Tag } from '@/components/ui/tag'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { timeAgo } from '@/lib/time'

import { useDataSources, useTestSavedDataSource } from './hooks'
import { ReadOnlyHint } from './ReadOnlyHint'
import { StatusBadge } from './StatusBadge'
import type { DataSource } from './types'

interface Notice {
  notice?: string
  variant?: 'success' | 'info' | 'error'
}

function EmptyState({ canManage }: { canManage: boolean }) {
  const navigate = useNavigate()
  return (
    <div className="flex flex-col items-center gap-4 border-y border-slate-200 px-6 py-14 text-center">
      <span className="flex size-11 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-ink">
        <Database aria-hidden className="size-5" />
      </span>
      <div className="flex max-w-md flex-col gap-1">
        <h2 className="text-base font-semibold text-slate-950">Nenhum banco de dados conectado</h2>
        <p className="text-sm text-slate-500">
          Conecte o banco de dados do sistema da sua empresa (por exemplo, o de RH) para que o RelatAI possa
          montar relatórios com essas informações.
        </p>
      </div>
      {canManage && (
        <Button onClick={() => navigate('/fontes/nova')}>
          <Plus aria-hidden className="size-4" /> Conectar banco de dados
        </Button>
      )}
      <p className="max-w-md text-[0.8125rem] text-slate-500">
        Você vai precisar do endereço do servidor, da porta, do nome do banco, de um usuário e da senha. Se não
        souber, peça ao TI.
      </p>
    </div>
  )
}

/**
 * Um banco conectado no estilo documento do protótipo “Papel”: o nome, as propriedades (situação,
 * servidor, usuário, tabelas, verificação) e as ações; uma linha fina separa um banco do outro.
 */
function DataSourceCard({ source, canManage }: { source: DataSource; canManage: boolean }) {
  const test = useTestSavedDataSource()
  const testing = test.isPending && test.variables === source.id

  return (
    <section role="region" aria-label={source.name} className="flex flex-col gap-5 border-t border-slate-200 pt-7">
      <div className="flex flex-col gap-1">
        <h2 className="text-2xl font-semibold tracking-tight text-slate-950">{source.name}</h2>
        <p className="text-sm text-slate-500">
          {source.kind_label}, {source.database}
        </p>
      </div>

      <PropList>
        <Prop icon={Activity} label="Situação">
          <StatusBadge status={source.status} />
        </Prop>
        <Prop icon={Server} label="Servidor">
          <span className="font-mono text-[0.8125rem]">
            {source.host}:{source.port}
          </span>
        </Prop>
        <Prop icon={UserRound} label="Usuário">
          <span className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[0.8125rem]">{source.username}</span>
            {source.status === 'ok' && source.read_only === true && <Tag tint="blue">Somente leitura</Tag>}
          </span>
        </Prop>
        <Prop icon={Table2} label="Tabelas">
          {source.discovered_table_count !== null
            ? `${source.discovered_table_count}, lidas ${source.discovered_at ? timeAgo(source.discovered_at) : '—'}`
            : 'Ainda não lidas'}
        </Prop>
        <Prop icon={Clock} label="Verificada">
          {source.last_tested_at ? timeAgo(source.last_tested_at) : 'Ainda não'}
        </Prop>
      </PropList>

      {source.status === 'error' && source.last_test_message && <Alert variant="error">{source.last_test_message}</Alert>}
      {source.status === 'ok' && <ReadOnlyHint readOnly={source.read_only} />}
      {test.isError && test.variables === source.id && <Alert variant="error">{authErrorMessage(test.error)}</Alert>}

      {(canManage || source.discovered_at) && (
        <div className="flex flex-wrap gap-2">
          {source.discovered_at ? (
            <Link to={`/fontes/${source.id}/tabelas`} className={buttonVariants()}>
              <Table2 aria-hidden className="size-4" /> Ver tabelas
            </Link>
          ) : (
            canManage &&
            source.status === 'ok' && (
              <Link to={`/fontes/${source.id}/tabelas`} className={buttonVariants()}>
                <ScanSearch aria-hidden className="size-4" /> Descobrir tabelas
              </Link>
            )
          )}
          {canManage && (
            <>
              <Button variant="secondary" onClick={() => test.mutate(source.id)} disabled={testing}>
                {testing ? <Spinner /> : <RefreshCw aria-hidden className="size-4" />}
                {testing ? 'Testando…' : 'Testar conexão'}
              </Button>
              <Link to={`/fontes/${source.id}`} className={buttonVariants({ variant: 'ghost' })}>
                <Pencil aria-hidden className="size-4" /> Editar
              </Link>
            </>
          )}
        </div>
      )}
    </section>
  )
}

export function DataSourcesPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const { notice, variant = 'success' } = (location.state ?? {}) as Notice
  const canManage = useCan('datasource:manage')
  const sources = useDataSources()

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title="Banco de dados"
        actions={
          canManage &&
          sources.data &&
          sources.data.length > 0 && (
            <Button onClick={() => navigate('/fontes/nova')}>
              <Plus aria-hidden className="size-4" /> Conectar banco de dados
            </Button>
          )
        }
      />

      {notice && (
        <Alert variant={variant} className="-mt-4">
          {notice}
        </Alert>
      )}

      {sources.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Carregando…
        </div>
      ) : sources.isError ? (
        <Alert variant="error">{authErrorMessage(sources.error)}</Alert>
      ) : sources.data.length === 0 ? (
        <EmptyState canManage={canManage} />
      ) : (
        <div className="flex flex-col gap-10">
          {sources.data.map((source) => (
            <DataSourceCard key={source.id} source={source} canManage={canManage} />
          ))}
        </div>
      )}
    </div>
  )
}
