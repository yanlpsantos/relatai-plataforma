import { useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'

/** Outra pessoa salvou enquanto você editava: nada é sobrescrito sem querer. */
export function ConflictDialog({
  message,
  name,
  busy,
  error,
  onCopy,
  onDiscard,
  onClose,
}: {
  message: string
  name: string
  busy: boolean
  error: string | null
  onCopy: (name: string) => void
  onDiscard: () => void
  onClose: () => void
}) {
  const [copyName, setCopyName] = useState(`${name} (cópia)`.slice(0, 120))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (copyName.trim()) onCopy(copyName.trim())
  }
  return (
    <Dialog title="Outra pessoa salvou este relatório" description={message} onClose={busy ? undefined : onClose}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <FormField label="Salvar as suas mudanças como um relatório novo" error={error}>
          <Input value={copyName} onChange={(e) => setCopyName(e.target.value)} maxLength={120} />
        </FormField>
        <Button type="submit" disabled={busy || !copyName.trim()}>
          {busy && <Spinner />} Salvar como cópia
        </Button>
        <Button variant="secondary" onClick={onDiscard} disabled={busy}>
          Descartar as minhas mudanças e abrir a versão atual
        </Button>
        <Button variant="ghost" onClick={onClose} disabled={busy}>
          Voltar ao editor
        </Button>
      </form>
    </Dialog>
  )
}
