/**
 * Preferências locais do navegador (ex.: menu recolhido). Podem não existir (janela anônima,
 * storage bloqueado): nunca guardar aqui nada que precise persistir de verdade.
 */
export function readFlag(key: string): boolean {
  try {
    return window.localStorage.getItem(key) === '1'
  } catch {
    return false
  }
}

export function writeFlag(key: string, value: boolean): void {
  try {
    window.localStorage.setItem(key, value ? '1' : '0')
  } catch {
    // sem storage disponível: a preferência vale só até recarregar a página
  }
}
