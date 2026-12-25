import { ShieldAlert, ShieldCheck } from 'lucide-react'

/** Orienta sobre o usuário do banco: o ideal é um usuário que só consegue ler. */
export function ReadOnlyHint({ readOnly }: { readOnly: boolean | null }) {
  if (readOnly === null) return null
  if (readOnly) {
    return (
      <p className="flex items-center gap-1.5 text-[0.8125rem] text-tag-green">
        <ShieldCheck aria-hidden className="size-3.5" /> Usuário somente leitura — ótimo.
      </p>
    )
  }
  return (
    <p className="flex items-start gap-1.5 text-[0.8125rem] text-tag-yellow">
      <ShieldAlert aria-hidden className="mt-px size-3.5 shrink-0" />
      <span>
        Este usuário consegue alterar dados. O RelatAI só consulta, mas por segurança recomendamos pedir ao TI
        um usuário somente leitura.
      </span>
    </p>
  )
}
