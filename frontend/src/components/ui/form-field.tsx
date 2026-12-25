import { useId, type ReactElement, type ReactNode } from 'react'
import { cloneElement } from 'react'

import { Label } from './label'

interface FieldControlProps {
  id?: string
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}

/** Rótulo + controle + dica/erro, com os atributos de acessibilidade ligados. */
export function FormField({
  label,
  hint,
  error,
  action,
  children,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  /** Elemento à direita do rótulo (ex.: link "Esqueci minha senha"). */
  action?: ReactNode
  children: ReactElement<FieldControlProps>
}) {
  const id = useId()
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        {action}
      </div>
      {cloneElement(children, {
        id,
        'aria-invalid': error ? true : undefined,
        'aria-describedby': describedBy,
      })}
      {error ? (
        <p id={`${id}-error`} className="text-xs text-red-700">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-xs text-slate-500">
          {hint}
        </p>
      ) : null}
    </div>
  )
}
