import { useEffect } from 'react'

export const UNSAVED_CHANGES_MESSAGE = 'Há alterações não salvas. Sair mesmo assim?'

/**
 * Enquanto `active`, pergunta antes de sair da tela: ao fechar/recarregar a aba e ao clicar em
 * qualquer link (inclusive do menu). O listener fica na fase de captura do `document`, antes do
 * React Router tratar o clique.
 */
export function useUnsavedChangesWarning(active: boolean) {
  useEffect(() => {
    if (!active) return
    const onBeforeUnload = (event: BeforeUnloadEvent) => event.preventDefault()
    const onClick = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest('a[href]') : null
      // Baixar um arquivo (link com `download`) não sai da tela: nada se perde.
      if (!link || link.hasAttribute('download') || window.confirm(UNSAVED_CHANGES_MESSAGE)) return
      event.preventDefault()
      event.stopPropagation()
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    document.addEventListener('click', onClick, true)
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload)
      document.removeEventListener('click', onClick, true)
    }
  }, [active])
}
