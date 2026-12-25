import { ChevronDown } from 'lucide-react'
import { useRef, useState, type ComponentProps, type KeyboardEvent } from 'react'

import { cn } from '@/lib/utils'

import { AiMark } from './AiMark'
import { CopilotPanel } from './CopilotPanel'

/**
 * O Copilot como uma bolinha no canto inferior direito: clicar abre a conversa numa janela por
 * cima da tela, sem tirar o lugar das propriedades. Fechar só esconde — o texto digitado e um
 * pedido em andamento continuam lá ao abrir de novo.
 */
export function CopilotBubble(props: Omit<ComponentProps<typeof CopilotPanel>, 'onClose'>) {
  const [open, setOpen] = useState(false)
  // Só monta a conversa (que abre no servidor) depois do primeiro clique.
  const [opened, setOpened] = useState(false)
  // A IA trabalhando: o anel da bolinha gira (também com a conversa fechada).
  const [busy, setBusy] = useState(false)
  const bubble = useRef<HTMLButtonElement>(null)

  const toggle = () => {
    setOpened(true)
    setOpen((current) => !current)
  }
  const close = () => {
    setOpen(false)
    bubble.current?.focus()
  }
  const onKey = (event: KeyboardEvent) => {
    // Esc numa janela aberta pelo Copilot (ex.: a lista de uma conta) fecha só ela.
    if (event.key !== 'Escape' || (event.target as HTMLElement).closest?.('[aria-modal="true"]')) return
    event.stopPropagation()
    close()
  }

  return (
    <>
      {opened && (
        <div
          role="dialog"
          aria-label="Copilot"
          hidden={!open}
          onKeyDown={onKey}
          className="fixed right-6 bottom-24 z-40 flex h-[min(38rem,calc(100svh-8rem))] w-[min(25rem,calc(100vw-3rem))] flex-col overflow-hidden rounded-[1.25rem] border border-slate-200 bg-surface shadow-2xl"
        >
          <CopilotPanel {...props} onClose={close} onBusy={setBusy} />
        </div>
      )}
      <button
        ref={bubble}
        type="button"
        aria-label={open ? 'Fechar o Copilot' : 'Abrir o Copilot'}
        aria-expanded={open}
        title={open ? undefined : 'Copilot: peça mudanças no relatório em português'}
        onClick={toggle}
        className={cn(
          'group fixed right-6 bottom-6 z-40 grid size-13 place-items-center rounded-full bg-primary text-on-primary shadow-lg transition',
          'hover:-translate-y-0.5 hover:shadow-xl focus-visible:ring-4 focus-visible:ring-brand-200 focus-visible:outline-none',
        )}
      >
        {busy && <span aria-hidden className="ai-ring" />}
        {open ? (
          <ChevronDown aria-hidden className="size-5" />
        ) : (
          <AiMark tone="current" thinking={busy} className="size-6 transition-transform group-hover:rotate-12" />
        )}
      </button>
    </>
  )
}
