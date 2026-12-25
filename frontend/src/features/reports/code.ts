/** Código do relatório: 1 a 999, sempre mostrado com 3 dígitos (001). */
export const CODE_MAX = 999

export const formatCode = (code: number) => String(code).padStart(3, '0')

/** "7" ou "007" → 7; vazio, com letras ou fora de 1–999 → null. */
export function parseCode(text: string): number | null {
  const clean = text.trim()
  if (!/^\d{1,3}$/.test(clean)) return null
  const code = Number(clean)
  return code >= 1 && code <= CODE_MAX ? code : null
}
