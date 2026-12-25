import { Menu, Search, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'

import { LogoWordmark } from '@/components/brand/Logo'
import { useAuth } from '@/features/auth/auth-context'
import { readFlag, writeFlag } from '@/lib/storage'
import { cn } from '@/lib/utils'

import { Breadcrumbs } from './Breadcrumbs'
import { CommandPalette } from './CommandPalette'
import { WidePageContext } from './page-width'
import { Sidebar } from './Sidebar'

const COLLAPSED_KEY = 'relatai:sidebar-collapsed'

/** Celular/tablet: o menu lateral abre por cima do conteúdo. */
function MobileMenu({ onClose, onSearch }: { onClose: () => void; onSearch: () => void }) {
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    closeButton.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = previousOverflow
    }
  }, [onClose])

  return (
    <div role="dialog" aria-modal="true" aria-label="Menu" className="fixed inset-0 z-40 lg:hidden">
      <div aria-hidden className="absolute inset-0 bg-black/20 dark:bg-black/60" onClick={onClose} />
      <div className="relative flex h-full w-fit">
        <div className="flex h-full flex-col border-r border-slate-200 bg-frame">
          <Sidebar collapsed={false} onNavigate={onClose} onSearch={onSearch} />
        </div>
        <button
          ref={closeButton}
          type="button"
          onClick={onClose}
          aria-label="Fechar menu"
          className="mt-3 ml-3 flex size-9 items-center justify-center self-start rounded-md border border-slate-200 bg-surface text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          <X aria-hidden className="size-4" />
        </button>
      </div>
    </div>
  )
}

/** Atalho com Ctrl (ou ⌘ no Mac), fora de campos de texto quando `outsideFields`. */
function isShortcut(event: KeyboardEvent, key: string, outsideFields = false) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== key) return false
  const target = event.target instanceof Element ? event.target : null
  return !(outsideFields && target?.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]'))
}

/** Iniciais para o atalho da conta no topo (“Administrador Demo” → “AD”). */
function initials(name: string): string {
  const parts = name.trim().split(/\s+/)
  return ((parts[0]?.[0] ?? '') + (parts.length > 1 ? (parts.at(-1)?.[0] ?? '') : '')).toUpperCase()
}

/**
 * Moldura do sistema no visual “Papel”: menu lateral em tom osso à esquerda (logo, busca, menu) e
 * o conteúdo em branco, com uma faixa fina no topo (caminho da página e conta).
 */
export function AppShell() {
  const auth = useAuth()
  const { pathname } = useLocation()
  const [collapsed, setCollapsed] = useState(() => readFlag(COLLAPSED_KEY))
  const [mobileOpen, setMobileOpen] = useState(false)
  const [searching, setSearching] = useState(false)
  // Página larga (ex.: relatório pronto em paisagem ou planilha): sem a largura máxima.
  const [wide, setWide] = useState(false)
  const closeMobile = useCallback(() => setMobileOpen(false), [])
  const closeSearch = useCallback(() => setSearching(false), [])
  const openSearch = useCallback(() => setSearching(true), [])
  const openSearchFromMenu = useCallback(() => {
    setMobileOpen(false)
    setSearching(true)
  }, [])

  // Trocar de página (inclusive voltar/avançar do navegador) fecha o menu do celular.
  const [lastPath, setLastPath] = useState(pathname)
  if (pathname !== lastPath) {
    setLastPath(pathname)
    setMobileOpen(false)
  }

  const toggleCollapsed = useCallback(() => {
    setCollapsed((value) => {
      writeFlag(COLLAPSED_KEY, !value)
      return !value
    })
  }, [])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (isShortcut(event, 'k')) {
        event.preventDefault()
        setSearching((value) => !value)
      } else if (isShortcut(event, 'b', true) && window.matchMedia?.('(min-width: 1024px)').matches) {
        event.preventDefault()
        toggleCollapsed()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [toggleCollapsed])

  if (auth.status !== 'authenticated') return null

  return (
    <div className="flex min-h-svh bg-surface">
      {/* Menu lateral (computador): coluna em tom osso, do topo ao pé da tela, com logo e busca. */}
      <div className="sticky top-0 z-20 hidden h-svh shrink-0 border-r border-slate-200 bg-frame lg:block">
        <Sidebar collapsed={collapsed} onToggleCollapsed={toggleCollapsed} onSearch={openSearch} />
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Topo do conteúdo: o caminho da página e a conta. No celular, menu, logo e busca. */}
        <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 bg-surface/90 px-3 backdrop-blur sm:px-6">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            aria-label="Abrir menu"
            className="flex size-9 items-center justify-center rounded-md text-ink outline-none hover:bg-ink/5 focus-visible:ring-2 focus-visible:ring-brand-500 lg:hidden"
          >
            <Menu aria-hidden className="size-5" />
          </button>
          <Link to="/" aria-label="RelatAI — início" className="flex shrink-0 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-brand-500 lg:hidden">
            <LogoWordmark />
          </Link>
          <Breadcrumbs className="hidden flex-1 lg:flex" />
          <span className="flex-1 lg:hidden" />
          <button
            type="button"
            onClick={openSearch}
            aria-label="Buscar"
            className="flex size-9 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-ink/5 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500 lg:hidden"
          >
            <Search aria-hidden className="size-[1.125rem]" />
          </button>
          <Link
            to="/conta"
            aria-label="Minha conta"
            title={auth.user.full_name}
            className="flex size-7 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-slate-50 text-[11px] font-semibold text-ink outline-none hover:border-slate-300 focus-visible:ring-2 focus-visible:ring-brand-500"
          >
            {initials(auth.user.full_name)}
          </Link>
        </header>

        {mobileOpen && <MobileMenu onClose={closeMobile} onSearch={openSearchFromMenu} />}
        {searching && <CommandPalette onClose={closeSearch} />}

        <main className="flex min-w-0 flex-1 flex-col">
          <div className={cn('mx-auto w-full px-4 py-6 sm:px-6 sm:py-10 lg:px-10 lg:py-14', !wide && 'max-w-5xl')}>
            <WidePageContext value={setWide}>
              <Outlet />
            </WidePageContext>
          </div>
        </main>
      </div>
    </div>
  )
}
