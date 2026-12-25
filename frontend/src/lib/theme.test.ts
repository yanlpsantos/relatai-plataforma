import { afterEach, describe, expect, it } from 'vitest'

import { isAuthPath, setTheme, themeForPath } from './theme'

describe('themeForPath', () => {
  afterEach(() => window.localStorage.clear())

  it('telas de acesso abrem no escuro quando ninguém escolheu', () => {
    expect(themeForPath('/login')).toBe('dark')
    expect(themeForPath('/esqueci-senha/')).toBe('dark')
    expect(themeForPath('/')).toBe('light')
    expect(themeForPath('/relatorios')).toBe('light')
  })

  it('respeita a escolha feita neste navegador', () => {
    setTheme('light')
    expect(themeForPath('/login')).toBe('light')
    setTheme('dark')
    expect(themeForPath('/login')).toBe('dark')
    expect(themeForPath('/relatorios')).toBe('dark')
  })

  it('reconhece só as rotas de acesso', () => {
    expect(['/login', '/cadastro', '/verificar-email', '/redefinir-senha', '/convite'].every(isAuthPath)).toBe(true)
    expect(isAuthPath('/login/outra')).toBe(false)
    expect(isAuthPath('/conta')).toBe(false)
  })
})
