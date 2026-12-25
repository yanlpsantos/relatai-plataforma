import { Fragment } from 'react'
import { Link, matchPath, useLocation } from 'react-router'

import { useAuth } from '@/features/auth/auth-context'
import { findCategory } from '@/features/reports/categories'
import { useCategories, useReports } from '@/features/reports/hooks'
import type { CategoriesOverview, ReportSummary } from '@/features/reports/types'
import { cn } from '@/lib/utils'

interface Crumb {
  label: string
  to?: string
}

const folderLink = (id: string) => `/relatorios?categoria=${id}`

/** Pasta (e a categoria-mãe, numa subcategoria) como migalhas que levam à lista da pasta. */
function folderCrumbs(overview: CategoriesOverview | undefined, id: string | null): Crumb[] {
  const found = findCategory(overview, id)
  if (!found) return []
  return [
    ...(found.parent ? [{ label: found.parent.name }] : []),
    { label: found.category.name, to: folderLink(found.category.id) },
  ]
}

function reportCrumbs(report: ReportSummary | undefined, overview: CategoriesOverview | undefined, id: string): Crumb[] {
  return [
    { label: 'Relatórios', to: '/relatorios' },
    ...(report?.category ? folderCrumbs(overview, report.category.id) : []),
    { label: report?.name ?? 'Relatório', to: `/relatorios/${id}` },
  ]
}

/** O caminho da página atual, a partir das rotas do sistema. */
function useCrumbs(): Crumb[] {
  const { pathname, search } = useLocation()
  const auth = useAuth()
  const canRun = auth.status === 'authenticated' && auth.user.permissions.includes('report:run')
  const reportMatch = matchPath('/relatorios/:id/*', pathname)
  const reportId = reportMatch && !['novo', 'categorias'].includes(reportMatch.params.id ?? '') ? reportMatch.params.id : null
  const categories = useCategories(canRun && pathname.startsWith('/relatorios'))
  const reports = useReports(canRun && Boolean(reportId))

  if (pathname === '/') return [{ label: 'Início' }]
  if (pathname === '/relatorios') {
    const chosen = new URLSearchParams(search).get('categoria')
    return chosen ? [{ label: 'Relatórios', to: '/relatorios' }, ...folderCrumbs(categories.data, chosen)] : [{ label: 'Relatórios' }]
  }
  if (pathname === '/relatorios/novo') {
    const chosen = new URLSearchParams(search).get('categoria')
    return [{ label: 'Relatórios', to: '/relatorios' }, ...folderCrumbs(categories.data, chosen), { label: 'Novo relatório' }]
  }
  if (pathname === '/relatorios/categorias') return [{ label: 'Relatórios', to: '/relatorios' }, { label: 'Organizar categorias' }]
  if (reportId) {
    const report = reports.data?.find((r) => r.id === reportId)
    const base = reportCrumbs(report, categories.data, reportId)
    return pathname.endsWith('/versoes') ? [...base, { label: 'Histórico' }] : base
  }
  if (pathname === '/agendamentos') return [{ label: 'Agendamentos' }]
  if (pathname === '/agendamentos/novo') return [{ label: 'Agendamentos', to: '/agendamentos' }, { label: 'Novo agendamento' }]
  if (pathname.startsWith('/agendamentos/')) return [{ label: 'Agendamentos', to: '/agendamentos' }, { label: 'Agendamento' }]

  const sources: Crumb = { label: 'Banco de dados', to: '/fontes' }
  if (pathname === '/fontes') return [{ label: 'Configurações' }, { label: 'Banco de dados' }]
  if (pathname === '/fontes/nova') return [sources, { label: 'Conectar banco de dados' }]
  const table = matchPath('/fontes/:id/tabelas/:tableId', pathname)
  if (table) return [sources, { label: 'Tabelas', to: `/fontes/${table.params.id}/tabelas` }, { label: 'Tabela' }]
  if (matchPath('/fontes/:id/tabelas', pathname)) return [sources, { label: 'Tabelas' }]
  if (matchPath('/fontes/:id/sugestoes/:studyId', pathname)) return [sources, { label: 'Sugestões' }]
  if (matchPath('/fontes/:id', pathname)) return [sources, { label: 'Editar conexão' }]

  if (pathname === '/usuarios') return [{ label: 'Configurações' }, { label: 'Usuários' }]
  if (pathname === '/conta') return [{ label: 'Configurações' }, { label: 'Minha conta' }]
  return []
}

/** “Relatórios / Colaborador / Documentos / Nome do relatório” no topo do conteúdo. */
export function Breadcrumbs({ className }: { className?: string }) {
  const crumbs = useCrumbs()
  if (crumbs.length === 0) return <span className={className} />
  return (
    <nav aria-label="Você está em" className={cn('min-w-0', className)}>
      <ol className="flex min-w-0 items-center gap-2 text-sm whitespace-nowrap text-slate-500">
        {crumbs.map((crumb, index) => {
          const last = index === crumbs.length - 1
          return (
            <Fragment key={`${crumb.label}-${index}`}>
              {index > 0 && (
                <li aria-hidden className="text-slate-300">
                  /
                </li>
              )}
              <li className={cn('min-w-0', last ? 'truncate text-ink' : 'shrink-0')}>
                {crumb.to && !last ? (
                  <Link to={crumb.to} className="rounded-sm outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500">
                    {crumb.label}
                  </Link>
                ) : (
                  <span aria-current={last ? 'page' : undefined}>{crumb.label}</span>
                )}
              </li>
            </Fragment>
          )
        })}
      </ol>
    </nav>
  )
}
