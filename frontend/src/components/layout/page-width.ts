import { createContext, useContext, useEffect } from 'react'

/** Liga e desliga a página larga do `AppShell` (sem a largura máxima do conteúdo). */
export const WidePageContext = createContext<((wide: boolean) => void) | null>(null)

/** Enquanto `wide`, a página usa toda a largura da tela (ex.: relatório pronto em paisagem). */
export function useWidePage(wide: boolean) {
  const setWide = useContext(WidePageContext)
  useEffect(() => {
    if (!setWide || !wide) return
    setWide(true)
    return () => setWide(false)
  }, [setWide, wide])
}
