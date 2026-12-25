import { CalendarClock, Database, FileText, House, LayoutGrid, Settings, UserRound, Users, type LucideIcon } from 'lucide-react'

export interface NavLinkEntry {
  type: 'link'
  to: string
  label: string
  icon: LucideIcon
  end?: boolean
  permission?: string
}

export interface NavChild {
  to: string
  label: string
  permission?: string
  /** `search`: a parte `?…` do endereço (ex.: `?categoria=…`). */
  isActive: (pathname: string, search: string) => boolean
  /** Um nível abaixo (subcategorias), abrindo e fechando por uma setinha. */
  children?: NavChild[]
}

export interface NavGroupEntry {
  type: 'group'
  id: string
  label: string
  icon: LucideIcon
  permission?: string
  /** Quando o grupo conta como aberto (sem isto: quando um subitem está ativo). */
  match?: (pathname: string) => boolean
  /** Página do grupo (menu recolhido); com ela, o grupo aparece mesmo sem subitens ainda. */
  to?: string
  children: NavChild[]
}

export type NavEntry = NavLinkEntry | NavGroupEntry

export interface NavSection {
  id: string
  label: string
  /** O título da seção é um item do menu (abre e fecha os de dentro), com ícone como os outros. */
  icon: LucideIcon
  entries: NavEntry[]
}

/** Menu lateral, por seções. Só entram páginas que existem de verdade. */
export const NAV: NavSection[] = [
  {
    id: 'principal',
    label: 'Menu',
    icon: LayoutGrid,
    entries: [
      { type: 'link', to: '/', label: 'Início', icon: House, end: true },
      {
        type: 'group',
        id: 'relatorios',
        label: 'Relatórios',
        icon: FileText,
        permission: 'report:run',
        // Também dentro de um relatório (rodar, histórico): o grupo continua aberto.
        match: (p) => p === '/relatorios' || p.startsWith('/relatorios/'),
        // Só as pastas: as categorias da organização (ver `withReportCategories`). A página
        // “Relatórios” (as pastas em cartões) é a do grupo.
        to: '/relatorios',
        children: [],
      },
      { type: 'link', to: '/agendamentos', label: 'Agendamentos', icon: CalendarClock, permission: 'report:create' },
    ],
  },
  {
    id: 'configuracoes',
    label: 'Configurações',
    icon: Settings,
    entries: [
      {
        type: 'group',
        id: 'fontes',
        label: 'Banco de dados',
        icon: Database,
        permission: 'datasource:read',
        children: [
          {
            to: '/fontes',
            label: 'Todos os bancos',
            // Inclui o que é de um banco (edição, tabelas), mas não a página de nova conexão.
            isActive: (p) => p === '/fontes' || (p.startsWith('/fontes/') && p !== '/fontes/nova'),
          },
          {
            to: '/fontes/nova',
            label: 'Conectar banco de dados',
            permission: 'datasource:manage',
            isActive: (p) => p === '/fontes/nova',
          },
        ],
      },
      { type: 'link', to: '/usuarios', label: 'Usuários', icon: Users, permission: 'user:manage' },
      { type: 'link', to: '/conta', label: 'Minha conta', icon: UserRound },
    ],
  },
]

/** Remove o que o usuário não pode acessar (a API continua sendo a garantia). */
export function visibleNav(entries: NavEntry[], permissions: string[]): NavEntry[] {
  const allowed = (permission?: string) => !permission || permissions.includes(permission)
  return entries.flatMap((entry): NavEntry[] => {
    if (!allowed(entry.permission)) return []
    if (entry.type === 'link') return [entry]
    const children = entry.children.filter((child) => allowed(child.permission))
    return children.length > 0 || entry.to ? [{ ...entry, children }] : []
  })
}

/** Aplica `visibleNav` em cada seção e remove as que ficarem vazias. */
export function visibleSections(sections: NavSection[], permissions: string[]): NavSection[] {
  return sections.flatMap((section) => {
    const entries = visibleNav(section.entries, permissions)
    return entries.length > 0 ? [{ ...section, entries }] : []
  })
}

const categoryLink = (id: string, label: string): NavChild => ({
  to: `/relatorios?categoria=${id}`,
  label,
  isActive: (p, q) => p === '/relatorios' && new URLSearchParams(q).get('categoria') === id,
})

interface CategoryTree {
  categories: { id: string; name: string; subcategories: { id: string; name: string }[] }[]
}

/** Põe as categorias (com as subcategorias) em “Relatórios”. */
export function withReportCategories(sections: NavSection[], overview: CategoryTree | undefined): NavSection[] {
  if (!overview) return sections
  const links = [
    ...overview.categories.map((category) => ({
      ...categoryLink(category.id, category.name),
      ...(category.subcategories.length > 0 && {
        children: category.subcategories.map((sub) => categoryLink(sub.id, sub.name)),
      }),
    })),
  ]
  return sections.map((section) => ({
    ...section,
    entries: section.entries.map((entry) =>
      entry.type === 'group' && entry.id === 'relatorios' ? { ...entry, children: [...entry.children, ...links] } : entry,
    ),
  }))
}
