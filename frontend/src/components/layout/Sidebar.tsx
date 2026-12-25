import { PanelLeftClose, PanelLeftOpen, Search } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router'

import { LogoMark, LogoWordmark } from '@/components/brand/Logo'
import { useAuth } from '@/features/auth/auth-context'
import { useCategories } from '@/features/reports/hooks'
import { cn } from '@/lib/utils'

import {
  NAV,
  visibleSections,
  withReportCategories,
  type NavChild,
  type NavGroupEntry,
  type NavLinkEntry,
  type NavSection,
} from './navigation'

/*
 * Menu lateral no visual “Papel” (estilo documento): fundo osso, itens baixos, o aberto num cinza
 * um pouco mais forte, e “+” / “−” para abrir e fechar grupos, pastas e seções.
 */
const focusRing = 'outline-none focus-visible:ring-2 focus-visible:ring-brand-500'
const rowBase = cn('flex h-[1.875rem] w-full items-center gap-2.5 rounded-md pr-2 text-sm transition-colors', focusRing)
const rowIdle = 'text-ink hover:bg-ink/[0.04]'
const rowActive = 'bg-selected font-medium text-slate-950'
/** Espaço da coluna do “+”/“−” (os itens sem subitens ficam alinhados com os que têm). */
const toggleColumn = 'pl-[1.625rem]'

/** “+” fechado, “−” aberto (o estado já está no aria-expanded do botão). */
function PlusMinus({ open, className }: { open: boolean; className?: string }) {
  return (
    <span aria-hidden className={cn('w-4 shrink-0 text-center font-mono text-sm leading-none text-slate-500', className)}>
      {open ? '−' : '+'}
    </span>
  )
}

/** Dica do menu recolhido: aparece com o mouse ou com foco de teclado (o nome já está em sr-only). */
const revealOnHover =
  'invisible opacity-0 transition-opacity group-hover/item:visible group-hover/item:opacity-100 group-has-[:focus-visible]/item:visible group-has-[:focus-visible]/item:opacity-100'

function Hint({ children }: { children: ReactNode }) {
  return (
    <span
      aria-hidden
      className={cn(
        'pointer-events-none absolute top-1/2 left-full z-50 ml-3 -translate-y-1/2 rounded-md bg-slate-900 px-2.5 py-1.5 text-xs font-medium whitespace-nowrap text-white shadow-md',
        revealOnHover,
      )}
    >
      {children}
    </span>
  )
}

interface ItemProps {
  collapsed: boolean
  onNavigate?: () => void
}

function LinkItem({ entry, collapsed, onNavigate }: ItemProps & { entry: NavLinkEntry }) {
  const Icon = entry.icon
  return (
    <li className="group/item relative">
      <NavLink
        to={entry.to}
        end={entry.end}
        onClick={onNavigate}
        className={({ isActive }) =>
          cn(rowBase, collapsed ? 'h-9 justify-center px-0' : toggleColumn, isActive ? rowActive : rowIdle)
        }
      >
        <Icon aria-hidden className="size-4 shrink-0" />
        <span className={cn('truncate', collapsed && 'sr-only')}>{entry.label}</span>
      </NavLink>
      {collapsed && <Hint>{entry.label}</Hint>}
    </li>
  )
}

function ChildLink({ child, active, onNavigate }: { child: NavChild; active: boolean; onNavigate?: () => void }) {
  return (
    <Link
      to={child.to}
      onClick={onNavigate}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'flex h-7 items-center rounded-md pr-2 text-[0.84375rem] transition-colors',
        toggleColumn,
        focusRing,
        active ? rowActive : 'text-slate-500 hover:bg-ink/[0.04] hover:text-ink',
      )}
    >
      {/* Nomes longos (“Obrigações legais (eSocial…)”) cortam: o nome inteiro ao passar o mouse. */}
      <span className="truncate" title={child.label}>
        {child.label}
      </span>
    </Link>
  )
}

/** Item do grupo; com subitens (subcategorias), ele não abre página: só abre e fecha o nível de baixo. */
function ChildItem({ child, onNavigate }: { child: NavChild; onNavigate?: () => void }) {
  const { pathname, search } = useLocation()
  const listId = useId()
  const here = (child.children ?? []).some((sub) => sub.isActive(pathname, search))
  // Aberto/fechado pelo usuário; ao entrar nele por outra navegação, volta a abrir.
  const [manual, setManual] = useState<boolean | null>(null)
  const [wasHere, setWasHere] = useState(here)
  if (here !== wasHere) {
    setWasHere(here)
    setManual(null)
  }
  const open = manual ?? here
  if (!child.children) return <ChildLink child={child} active={child.isActive(pathname, search)} onNavigate={onNavigate} />
  return (
    <>
      <button
        type="button"
        onClick={() => setManual(!open)}
        aria-expanded={open}
        aria-controls={listId}
        className={cn(
          'flex h-7 w-full items-center rounded-md pr-2 pl-0.5 text-left text-[0.84375rem] transition-colors',
          focusRing,
          here ? 'font-medium text-slate-950' : 'text-slate-500 hover:bg-ink/[0.04] hover:text-ink',
        )}
      >
        <PlusMinus open={open} className="w-[1.375rem]" />
        <span className="ml-0.5 min-w-0 flex-1 truncate" title={child.label}>
          {child.label}
        </span>
      </button>
      <ul id={listId} hidden={!open} className="ml-3">
        {child.children.map((sub) => (
          <li key={sub.to}>
            <ChildLink child={sub} active={sub.isActive(pathname, search)} onNavigate={onNavigate} />
          </li>
        ))}
      </ul>
    </>
  )
}

function GroupItem({ entry, collapsed, onNavigate }: ItemProps & { entry: NavGroupEntry }) {
  const { pathname, search } = useLocation()
  const listId = useId()
  const active = entry.match ? entry.match(pathname) : entry.children.some((child) => child.isActive(pathname, search))

  // Aberto/fechado pelo usuário; ao entrar no grupo por outra navegação, ele volta a abrir.
  const [manual, setManual] = useState<boolean | null>(null)
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    setManual(null)
  }
  const open = manual ?? active
  const Icon = entry.icon

  if (collapsed) {
    return (
      <li className="group/item relative">
        <Link
          to={entry.to ?? entry.children[0]?.to ?? '/'}
          onClick={onNavigate}
          aria-current={active ? 'true' : undefined}
          className={cn(rowBase, 'h-9 justify-center px-0', active ? rowActive : rowIdle)}
        >
          <Icon aria-hidden className="size-4 shrink-0" />
          <span className="sr-only">{entry.label}</span>
        </Link>
        {/* Painel com os subitens; o pl-3 mantém o hover ao atravessar o espaço até ele. Fechado,
            fica fora do layout (senão a lista de pastas, invisível, faz a página rolar). */}
        <div className="absolute top-0 left-full z-50 hidden pl-3 group-hover/item:block group-has-[:focus-visible]/item:block">
          <div className="max-h-[calc(100svh-6rem)] min-w-56 overflow-y-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg">
            <p aria-hidden className="px-2 pt-1 pb-1.5 text-xs font-medium text-slate-500">
              {entry.label}
            </p>
            <ul className="flex flex-col">
              {entry.children.flatMap((child) => [child, ...(child.children ?? []).map((sub) => ({ ...sub, sub: true }))]).map(
                (child) => (
                  <li key={child.to} className={'sub' in child ? 'pl-3' : undefined}>
                    {child.children ? (
                      <p className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-slate-500">{child.label}</p>
                    ) : (
                      <ChildLink child={child} active={child.isActive(pathname, search)} onNavigate={onNavigate} />
                    )}
                  </li>
                ),
              )}
            </ul>
          </div>
        </div>
      </li>
    )
  }

  return (
    <li>
      <button
        type="button"
        onClick={() => setManual(!open)}
        aria-expanded={open}
        aria-controls={listId}
        className={cn(rowBase, 'gap-0 pl-0.5', active ? 'font-medium text-slate-950 hover:bg-ink/[0.04]' : rowIdle)}
      >
        <PlusMinus open={open} className="w-[1.375rem]" />
        <span className="ml-0.5 flex min-w-0 flex-1 items-center gap-2.5">
          <Icon aria-hidden className="size-4 shrink-0" />
          <span className="flex-1 truncate text-left">{entry.label}</span>
        </span>
      </button>
      <ul id={listId} hidden={!open} className="mt-px mb-1 ml-3 flex flex-col gap-px">
        {entry.children.map((child) => (
          <li key={child.to}>
            <ChildItem child={child} onNavigate={onNavigate} />
          </li>
        ))}
      </ul>
    </li>
  )
}

const CLOSED_KEY = 'relatai:menu-sections-closed'

function readClosed(): string[] {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(CLOSED_KEY) ?? '[]')
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
  } catch {
    return []
  }
}

function writeClosed(id: string, closed: boolean) {
  const others = readClosed().filter((item) => item !== id)
  try {
    window.localStorage.setItem(CLOSED_KEY, JSON.stringify(closed ? [...others, id] : others))
  } catch {
    // sem storage: vale só até recarregar a página
  }
}

/** A página atual está dentro desta seção? */
function sectionActive(section: NavSection, pathname: string, search: string): boolean {
  return section.entries.some((entry) => {
    if (entry.type === 'link') return entry.end ? pathname === entry.to : pathname === entry.to || pathname.startsWith(`${entry.to}/`)
    if (entry.match) return entry.match(pathname)
    return entry.children.some((child) => child.isActive(pathname, search))
  })
}

/**
 * Seção do menu (“Menu”, “Configurações”): o título, discreto, abre e fecha os itens dela. A
 * escolha fica guardada; entrar numa página da seção por outro caminho abre a seção de novo.
 */
function SectionBlock({
  section,
  collapsed,
  first,
  onNavigate,
}: {
  section: NavSection
  collapsed: boolean
  first: boolean
  onNavigate?: () => void
}) {
  const { pathname, search } = useLocation()
  const listId = useId()
  const active = sectionActive(section, pathname, search)
  const [closed, setClosed] = useState(() => readClosed().includes(section.id))
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (active && closed) {
      setClosed(false)
      writeClosed(section.id, false)
    }
  }
  // Recolhido (só ícones), não há título para clicar: os itens aparecem sempre.
  const open = collapsed || !closed

  function toggle() {
    setClosed(!closed)
    writeClosed(section.id, !closed)
  }

  return (
    <div className={cn(!first && (collapsed ? 'mt-3 border-t border-slate-200 pt-3' : 'mt-4'))}>
      {!collapsed && (
        <button
          type="button"
          onClick={toggle}
          aria-expanded={open}
          aria-controls={listId}
          className={cn(
            'group/title flex w-full items-center gap-1.5 rounded-md px-2 pt-0.5 pb-1.5 text-left text-xs font-medium text-slate-500 hover:text-ink',
            focusRing,
          )}
        >
          <span className="flex-1 truncate">{section.label}</span>
          <PlusMinus open={open} className={cn(open && 'opacity-0 group-hover/title:opacity-100 group-focus-visible/title:opacity-100')} />
        </button>
      )}
      <ul id={listId} hidden={!open} className="flex flex-col gap-px">
        {section.entries.map((entry) =>
          entry.type === 'link' ? (
            <LinkItem key={entry.to} entry={entry} collapsed={collapsed} onNavigate={onNavigate} />
          ) : (
            <GroupItem key={entry.id} entry={entry} collapsed={collapsed} onNavigate={onNavigate} />
          ),
        )}
      </ul>
    </div>
  )
}

export function Sidebar({
  collapsed,
  onToggleCollapsed,
  onNavigate,
  onSearch,
}: {
  collapsed: boolean
  /** Só no desktop: alterna entre menu completo e só ícones (botão no pé do menu e Ctrl B). */
  onToggleCollapsed?: () => void
  /** No celular: fecha o menu ao escolher uma página. */
  onNavigate?: () => void
  /** Abre a busca (Ctrl K); o campo fica no topo do menu. */
  onSearch?: () => void
}) {
  const auth = useAuth()
  const permissions = auth.status === 'authenticated' ? auth.user.permissions : []
  const categories = useCategories(permissions.includes('report:run'))
  if (auth.status !== 'authenticated') return null
  const sections = visibleSections(withReportCategories(NAV, categories.data), permissions)
  const toggleLabel = collapsed ? 'Expandir menu' : 'Recolher menu'

  return (
    <aside
      aria-label="Menu lateral"
      className={cn('flex h-full flex-col px-2.5 pt-3.5 pb-2.5 transition-[width] duration-200 ease-out', collapsed ? 'w-[3.75rem]' : 'w-64')}
    >
      <Link
        to="/"
        onClick={onNavigate}
        aria-label="RelatAI — início"
        className={cn('mb-3.5 flex shrink-0 rounded-md py-1', collapsed ? 'justify-center' : 'px-2', focusRing)}
      >
        {collapsed ? <LogoMark className="size-5 text-ink" /> : <LogoWordmark />}
      </Link>

      {onSearch && (
        <div className="group/item relative mb-4 shrink-0">
          <button
            type="button"
            onClick={onSearch}
            aria-label="Buscar relatórios e páginas"
            aria-keyshortcuts="Control+K"
            className={cn(
              'flex h-8 w-full items-center gap-2 rounded-md border border-slate-200 bg-surface text-sm text-slate-500 hover:border-slate-300 hover:text-ink',
              collapsed ? 'justify-center' : 'pr-1.5 pl-2.5',
              focusRing,
            )}
          >
            <Search aria-hidden className="size-4 shrink-0" />
            {!collapsed && (
              <span aria-hidden className="flex-1 truncate text-left">
                Buscar…
              </span>
            )}
          </button>
          {collapsed && <Hint>Buscar</Hint>}
        </div>
      )}

      {/* Recolhido, o menu não rola: os painéis flutuantes precisam sair da barra. */}
      <nav aria-label="Principal" className={cn('min-h-0 flex-1 pb-4', collapsed ? 'overflow-visible' : '-mx-1 overflow-y-auto px-1')}>
        {sections.map((section, index) => (
          <SectionBlock
            key={section.id}
            section={section}
            collapsed={collapsed}
            first={index === 0}
            onNavigate={onNavigate}
          />
        ))}
      </nav>

      {onToggleCollapsed && (
        <div className="group/item relative shrink-0 pt-2">
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-label={toggleLabel}
            aria-keyshortcuts="Control+B"
            className={cn(rowBase, 'h-8 text-slate-500 hover:bg-ink/[0.04] hover:text-ink', collapsed ? 'justify-center px-0' : 'pl-2')}
          >
            {collapsed ? (
              <PanelLeftOpen aria-hidden className="size-4 shrink-0" />
            ) : (
              <PanelLeftClose aria-hidden className="size-4 shrink-0" />
            )}
            {!collapsed && <span className="flex-1 truncate text-left">{toggleLabel}</span>}
          </button>
          {collapsed && <Hint>{toggleLabel}</Hint>}
        </div>
      )}
    </aside>
  )
}
