import { useEffect, useRef, useState } from 'react'

/**
 * Menu que abre num botão: fecha ao clicar fora ou com Esc (o foco volta ao botão) e, ao abrir,
 * leva o foco ao primeiro item. O botão leva `aria-haspopup="menu"`; os itens, `role="menuitem"`.
 */
export function useMenu() {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      // O Esc fecha só o menu, não a janela em que ele está (captura: chega antes da janela).
      event.stopPropagation()
      setOpen(false)
      root.current?.querySelector<HTMLButtonElement>('button[aria-haspopup]')?.focus()
    }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape, true)
    root.current?.querySelector<HTMLElement>('[role="menuitem"], [role="menuitemradio"]')?.focus()
    return () => {
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', escape, true)
    }
  }, [open])
  return { open, setOpen, root }
}
