import { useSyncExternalStore } from 'react'

/**
 * Claro ou escuro. A escolha fica neste navegador (como o menu recolhido); `public/theme-init.js`
 * aplica a mesma regra antes da primeira pintura, para a tela não piscar clara ao abrir.
 *
 * As telas de acesso (entrar, cadastro, senha, convite) abrem no escuro, a não ser que a pessoa
 * tenha escolhido o claro neste navegador.
 */
export type ThemeChoice = 'light' | 'dark'

const KEY = 'relatai:theme'
const listeners = new Set<() => void>()

export function readTheme(): ThemeChoice {
  try {
    return window.localStorage.getItem(KEY) === 'dark' ? 'dark' : 'light'
  } catch {
    return 'light'
  }
}

/** Rotas das telas de acesso (as mesmas de `public/theme-init.js`). */
const AUTH_PATHS = ['/login', '/cadastro', '/verificar-email', '/esqueci-senha', '/redefinir-senha', '/convite']

export function isAuthPath(pathname: string): boolean {
  return AUTH_PATHS.includes(pathname.replace(/\/+$/, ''))
}

/** O tema da rota: a escolha da pessoa; nas telas de acesso, escuro se ela não escolheu o claro. */
export function themeForPath(pathname: string): ThemeChoice {
  if (!isAuthPath(pathname)) return readTheme()
  try {
    return window.localStorage.getItem(KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

/** Põe (ou tira) a classe `dark` no <html>, conforme a escolha. */
export function applyTheme(choice: ThemeChoice = readTheme()): void {
  const dark = choice === 'dark'
  document.documentElement.classList.toggle('dark', dark)
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#191919' : '#ffffff')
}

export function setTheme(choice: ThemeChoice): void {
  try {
    window.localStorage.setItem(KEY, choice)
  } catch {
    // sem storage: vale só até recarregar a página
  }
  applyTheme(choice)
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useTheme(): ThemeChoice {
  return useSyncExternalStore(subscribe, readTheme, () => 'light')
}
