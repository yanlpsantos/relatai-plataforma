import { ArrowUpRight, Plus } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { PageHeader } from '@/components/ui/page'
import { Tag } from '@/components/ui/tag'
import { useAuth } from '@/features/auth/auth-context'
import { useCan } from '@/features/auth/permissions'
import { useDataSources } from '@/features/datasources/hooks'
import { categoryTint } from '@/features/reports/categories'
import { formatCode } from '@/features/reports/code'
import { useCategories, useReports } from '@/features/reports/hooks'
import { useSchedules } from '@/features/schedules/api'
import { timeAgo } from '@/lib/time'
import { cn } from '@/lib/utils'

function firstName(fullName: string): string {
  return fullName.trim().split(/\s+/)[0] ?? fullName
}

function greeting(now = new Date()): string {
  const hour = now.getHours()
  return hour < 12 ? 'Bom dia' : hour < 18 ? 'Boa tarde' : 'Boa noite'
}

/** Célula do mosaico: borda de 1 px, cantos de 12 px, sem sombra. */
const cell = 'rounded-2xl border border-slate-200 p-6 sm:p-7'
const linkCell = cn(cell, 'outline-none transition-shadow hover:shadow-sm focus-visible:ring-2 focus-visible:ring-brand-500')

function Big({ children }: { children: ReactNode }) {
  return <b className="mt-auto block pt-4 text-[3.5rem] leading-none font-medium tracking-[-0.04em] text-slate-950 tabular-nums">{children}</b>
}

/** Os relatórios mexidos por último (os mais recentes primeiro). */
function RecentReports() {
  const reports = useReports()
  const categories = useCategories()
  const recent = [...(reports.data ?? [])].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 5)
  return (
    <section aria-labelledby="recent-title" className={cn(cell, 'sm:col-span-2 lg:col-span-4 lg:row-span-2')}>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h2 id="recent-title" className="text-[0.9375rem] font-semibold text-slate-950">
          Abertos recentemente
        </h2>
        <Link to="/relatorios" className="text-sm text-slate-500 underline decoration-slate-200 underline-offset-4 hover:text-ink hover:decoration-current">
          Todos os relatórios
        </Link>
      </div>
      {reports.isPending ? (
        <p className="py-6 text-sm text-slate-500">Carregando…</p>
      ) : recent.length === 0 ? (
        <p className="py-6 text-sm text-slate-500">Os relatórios da sua organização aparecem aqui.</p>
      ) : (
        <ul className="divide-y divide-slate-200">
          {recent.map((report) => (
            <li key={report.id}>
              <Link
                to={`/relatorios/${report.id}`}
                className="flex min-h-12 items-center gap-3.5 rounded-md px-1.5 py-1.5 text-sm outline-none hover:bg-ink/[0.04] focus-visible:ring-2 focus-visible:ring-brand-500"
              >
                <span className="w-8 shrink-0 font-mono text-[0.8125rem] text-slate-500">{formatCode(report.code)}</span>
                <span className="min-w-0 flex-1 truncate text-slate-950">{report.name}</span>
                {report.category && (
                  <Tag tint={categoryTint(categories.data, report.category)} className="hidden sm:inline-flex">
                    {report.category.name}
                  </Tag>
                )}
                <span className="shrink-0 text-slate-500">{timeAgo(report.updated_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function ReportsCount() {
  const reports = useReports()
  const categories = useCategories()
  if (!reports.data) return <div className={cn(cell, 'bg-tag-blue-bg lg:col-span-2')} />
  const folders = categories.data?.categories.length ?? 0
  const attention = reports.data.filter((r) => r.needs_attention).length
  return (
    <Link to="/relatorios" className={cn(linkCell, 'flex flex-col border-transparent bg-tag-blue-bg text-tag-blue lg:col-span-2')}>
      <span className="text-[0.8125rem] font-medium">Relatórios</span>
      <Big>{reports.data.length}</Big>
      <span className="mt-1.5 text-sm">
        {folders > 0 ? `em ${folders} ${folders === 1 ? 'pasta' : 'pastas'}` : 'disponíveis'}
        {attention > 0 && `, ${attention} para ajustar`}
      </span>
    </Link>
  )
}

function SourcesCount() {
  const sources = useDataSources()
  const canManage = useCan('datasource:manage')
  if (!sources.data) return <div className={cn(cell, 'bg-tag-green-bg lg:col-span-2')} />
  const total = sources.data.length
  if (total === 0) {
    return (
      <div className={cn(cell, 'flex flex-col gap-2 border-transparent bg-tag-green-bg text-tag-green lg:col-span-2')}>
        <span className="text-sm font-medium">Primeiro passo</span>
        <p className="text-sm">Conecte o banco de dados da sua empresa: é de lá que vêm as informações dos relatórios.</p>
        {canManage && (
          <Link
            to="/fontes/nova"
            className="mt-auto inline-flex h-9 items-center gap-2 self-start rounded-lg bg-primary px-3.5 text-sm font-medium text-on-primary outline-none hover:bg-primary-hover focus-visible:ring-2 focus-visible:ring-brand-500"
          >
            <Plus aria-hidden className="size-4" /> Conectar banco de dados
          </Link>
        )}
      </div>
    )
  }
  const failing = sources.data.filter((s) => s.status === 'error').length
  return (
    <Link to="/fontes" className={cn(linkCell, 'flex flex-col border-transparent bg-tag-green-bg text-tag-green lg:col-span-2')}>
      <span className="text-[0.8125rem] font-medium">Banco de dados</span>
      <Big>{total}</Big>
      <span className="mt-1.5 text-sm">
        {failing > 0 ? `${failing} com falha na conexão` : total === 1 ? 'conectado' : 'conectados'}
      </span>
    </Link>
  )
}

const DAY = new Intl.DateTimeFormat('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'America/Sao_Paulo' })
const TIME = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo' })

/** O próximo envio automático (o agendamento ativo que roda primeiro). */
function NextSend() {
  const schedules = useSchedules()
  const next = (schedules.data ?? [])
    .filter((s) => s.active && s.next_run_at)
    .sort((a, b) => (a.next_run_at ?? '').localeCompare(b.next_run_at ?? ''))[0]
  if (!next?.next_run_at) {
    return (
      <div className={cn(cell, 'flex flex-col gap-2 bg-slate-50 lg:col-span-3')}>
        <span className="text-[0.8125rem] font-medium text-slate-500">Próximo envio</span>
        <p className="text-sm text-slate-500">
          {schedules.isPending ? 'Carregando…' : 'Nenhum relatório agendado. Ele roda sozinho e vai por e-mail no horário marcado.'}
        </p>
        {!schedules.isPending && (
          <Link to="/agendamentos/novo" className="mt-auto text-sm text-slate-500 underline decoration-slate-200 underline-offset-4 hover:text-ink hover:decoration-current">
            Novo agendamento
          </Link>
        )}
      </div>
    )
  }
  const at = new Date(next.next_run_at)
  return (
    <Link to="/agendamentos" className={cn(linkCell, 'flex flex-col gap-1 bg-slate-50 lg:col-span-3')}>
      <span className="flex items-center justify-between text-[0.8125rem] font-medium text-slate-500">
        Próximo envio <ArrowUpRight aria-hidden className="size-4" />
      </span>
      <b className="mt-1.5 mb-1 font-mono text-[2.75rem] leading-none font-medium tracking-[-0.02em] text-slate-950 tabular-nums">{TIME.format(at)}</b>
      <span className="truncate text-sm text-slate-950">{next.report.name}</span>
      <span className="text-sm text-slate-500">
        {DAY.format(at)}, para {next.recipients.length} {next.recipients.length === 1 ? 'pessoa' : 'pessoas'}
      </span>
    </Link>
  )
}

const KEYS: [string[], string][] = [
  [['Ctrl', 'K'], 'Buscar'],
  [['Ctrl', 'B'], 'Recolher o menu'],
  [['Enter'], 'Abrir a linha'],
  [['Esc'], 'Fechar'],
]

function Shortcuts({ wide }: { wide: boolean }) {
  return (
    <section aria-labelledby="keys-title" className={cn(cell, wide ? 'lg:col-span-6' : 'lg:col-span-3')}>
      <h2 id="keys-title" className="text-[0.9375rem] font-semibold text-slate-950">
        Atalhos
      </h2>
      <dl className="mt-4 grid grid-cols-1 gap-x-5 gap-y-3.5 sm:grid-cols-2">
        {KEYS.map(([keys, label]) => (
          <div key={label} className="flex items-center gap-2.5">
            <dt className="flex gap-1">
              {keys.map((key) => (
                <kbd key={key} className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-ink">
                  {key}
                </kbd>
              ))}
            </dt>
            <dd className="text-sm text-slate-500">{label}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

export function DashboardPage() {
  const auth = useAuth()
  const canReadSources = useCan('datasource:read')
  const canRunReports = useCan('report:run')
  const canSchedule = useCan('report:create')
  if (auth.status !== 'authenticated') return null
  const { user } = auth

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title={`${greeting()}, ${firstName(user.full_name)}`}
        subtitle="Vamos transformar os dados da sua empresa em relatórios."
      />

      {/* Mosaico: cada célula é um conteúdo (nenhuma vazia); no celular, uma embaixo da outra. */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:auto-rows-[minmax(9.5rem,auto)] lg:grid-cols-6">
        {canRunReports && <RecentReports />}
        {canRunReports && <ReportsCount />}
        {canReadSources && <SourcesCount />}
        {canSchedule && <NextSend />}
        <Shortcuts wide={!canSchedule} />
      </div>
    </div>
  )
}
