import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it } from 'vitest'

import { AuthContext } from '@/features/auth/auth-context'
import { authenticatedAuth } from '@/test/render'

import { AppShell } from './AppShell'

const MANAGER = ['datasource:read', 'datasource:manage']

function renderShell(path: string, permissions: string[] = MANAGER) {
  const auth = authenticatedAuth(permissions)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AuthContext.Provider value={auth}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/" element={<p>Página inicial</p>} />
              <Route path="/fontes" element={<p>Lista de fontes</p>} />
              <Route path="/fontes/nova" element={<p>Nova conexão</p>} />
              <Route path="/conta" element={<p>Página da conta</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
  return auth
}

function sidebar() {
  return screen.getByRole('complementary', { name: 'Menu lateral' })
}

describe('AppShell (menu lateral)', () => {
  beforeEach(() => window.localStorage.clear())

  it('mostra só o que o usuário pode acessar', async () => {
    const user = userEvent.setup()
    renderShell('/')
    await user.click(within(sidebar()).getByRole('button', { name: 'Banco de dados' }))
    expect(within(sidebar()).getByRole('link', { name: /Conectar banco de dados/ })).toBeInTheDocument()
  })

  it('esconde a gestão para quem só pode ver, e o grupo inteiro para quem não pode', () => {
    renderShell('/fontes', ['datasource:read'])
    expect(within(sidebar()).getByRole('link', { name: /Todos os bancos/ })).toBeInTheDocument()
    expect(within(sidebar()).queryByRole('link', { name: /Conectar banco de dados/ })).not.toBeInTheDocument()
  })

  it('não mostra o banco de dados sem permissão', () => {
    renderShell('/', [])
    expect(within(sidebar()).getByRole('link', { name: 'Início' })).toBeInTheDocument()
    expect(within(sidebar()).queryByText('Banco de dados')).not.toBeInTheDocument()
  })

  it('abre o grupo da página atual e marca o item ativo', () => {
    renderShell('/fontes/nova')
    const group = within(sidebar()).getByRole('button', { name: 'Banco de dados' })
    expect(group).toHaveAttribute('aria-expanded', 'true')
    expect(within(sidebar()).getByRole('link', { name: /Conectar banco de dados/ })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(within(sidebar()).getByRole('link', { name: /Todos os bancos/ })).not.toHaveAttribute('aria-current')
  })

  it('recolhe o menu e lembra a escolha', async () => {
    const user = userEvent.setup()
    renderShell('/')
    await user.click(within(sidebar()).getByRole('button', { name: 'Recolher menu' }))

    expect(within(sidebar()).getByRole('button', { name: 'Expandir menu' })).toBeInTheDocument()
    expect(window.localStorage.getItem('relatai:sidebar-collapsed')).toBe('1')
    // Recolhido, os nomes continuam acessíveis (leitores de tela) e o grupo vira link direto.
    expect(within(sidebar()).getByRole('link', { name: 'Banco de dados' })).toHaveAttribute('href', '/fontes')
  })

  it('abre recolhido quando essa foi a última escolha', () => {
    window.localStorage.setItem('relatai:sidebar-collapsed', '1')
    renderShell('/')
    expect(within(sidebar()).getByRole('button', { name: 'Expandir menu' })).toBeInTheDocument()
  })

  it('abre e fecha as seções do menu pelo título e lembra a escolha', async () => {
    const user = userEvent.setup()
    renderShell('/')
    const section = within(sidebar()).getByRole('button', { name: 'Configurações' })
    expect(section).toHaveAttribute('aria-expanded', 'true')
    expect(within(sidebar()).getByRole('link', { name: 'Minha conta' })).toBeInTheDocument()

    await user.click(section)
    expect(section).toHaveAttribute('aria-expanded', 'false')
    expect(within(sidebar()).queryByRole('link', { name: 'Minha conta' })).not.toBeInTheDocument()
    expect(window.localStorage.getItem('relatai:menu-sections-closed')).toBe('["configuracoes"]')
    // A outra seção continua aberta.
    expect(within(sidebar()).getByRole('link', { name: 'Início' })).toBeInTheDocument()

    await user.click(section)
    expect(within(sidebar()).getByRole('link', { name: 'Minha conta' })).toBeInTheDocument()
  })

  it('recolhe e abre o menu com Ctrl B (fora dos campos de texto)', async () => {
    const user = userEvent.setup()
    window.matchMedia = ((query: string) => ({ matches: query.includes('min-width'), media: query })) as typeof window.matchMedia
    renderShell('/')
    await user.keyboard('{Control>}b{/Control}')
    expect(within(sidebar()).getByRole('button', { name: 'Expandir menu' })).toBeInTheDocument()
    await user.keyboard('{Control>}b{/Control}')
    expect(within(sidebar()).getByRole('button', { name: 'Recolher menu' })).toBeInTheDocument()
  })

  it('busca páginas com Ctrl K e abre a escolhida com Enter', async () => {
    const user = userEvent.setup()
    renderShell('/')
    await user.keyboard('{Control>}k{/Control}')
    const search = screen.getByRole('combobox', { name: 'Buscar relatórios e páginas' })
    expect(search).toHaveFocus()
    await user.type(search, 'conectar')
    expect(screen.getByRole('option', { name: /Conectar banco de dados/ })).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{Enter}')
    expect(screen.queryByRole('dialog', { name: 'Buscar' })).not.toBeInTheDocument()
    expect(screen.getByText('Nova conexão')).toBeInTheDocument()
  })

  it('fecha a busca com Esc', async () => {
    const user = userEvent.setup()
    renderShell('/')
    await user.click(within(sidebar()).getByRole('button', { name: 'Buscar relatórios e páginas' }))
    expect(screen.getByRole('dialog', { name: 'Buscar' })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Buscar' })).not.toBeInTheDocument()
  })

  it('no celular, abre o menu por cima e fecha com Esc ou ao escolher uma página', async () => {
    const user = userEvent.setup()
    renderShell('/fontes')

    await user.click(screen.getByRole('button', { name: 'Abrir menu' }))
    const dialog = screen.getByRole('dialog', { name: 'Menu' })
    expect(document.body.style.overflow).toBe('hidden')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(dialog).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Abrir menu' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('link', { name: 'Início' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText('Página inicial')).toBeInTheDocument()
    expect(document.body.style.overflow).toBe('')
  })
})
