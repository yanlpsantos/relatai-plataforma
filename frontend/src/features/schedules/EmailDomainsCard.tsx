import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { DocSection } from '@/components/ui/page'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'

import { saveEmailDomains, scheduleKeys, useEmailDomains } from './api'

const problemOf = (error: unknown) => (error instanceof ApiError && error.status < 500 ? error.message : authErrorMessage(error))

/** Para onde os relatórios agendados podem ir (dados de RH: limitar aos e-mails da empresa). Fica
 * aqui, junto dos agendamentos, para a configuração do envio estar toda num lugar só. */
export function EmailDomainsCard() {
  const queryClient = useQueryClient()
  const domains = useEmailDomains()
  const [draft, setDraft] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const text = draft ?? (domains.data?.domains ?? []).join('\n')
  const save = useMutation({
    mutationFn: () => saveEmailDomains(text.split(/[\s,;]+/).filter(Boolean)),
    onSuccess: (saved) => {
      queryClient.setQueryData(scheduleKeys.emailDomains, saved)
      setDraft(null)
      setNotice(
        saved.domains.length
          ? `Relatórios agendados só vão para e-mails de ${saved.domains.join(', ')}.`
          : 'Relatórios agendados podem ir para qualquer e-mail.',
      )
    },
  })
  return (
    <DocSection
      title="Para quem os relatórios podem ir"
      titleId="email-domains-title"
      description="Os agendamentos só mandam relatórios para e-mails destes domínios (ex.: empresa.com.br). Em branco: qualquer e-mail."
    >
      {notice && <Alert variant="success">{notice}</Alert>}
      {save.isError && <Alert variant="error">{problemOf(save.error)}</Alert>}
      <label className="flex flex-col gap-1.5 text-sm font-medium text-slate-950">
        Domínios permitidos
        <textarea
          value={text}
          onChange={(e) => {
            setNotice(null)
            setDraft(e.target.value)
          }}
          rows={3}
          placeholder="empresa.com.br…"
          spellCheck={false}
          disabled={domains.isPending}
          className="w-full rounded-lg border border-slate-200 bg-surface px-2.5 py-2 font-normal text-slate-900 hover:border-slate-300 focus-visible:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-100"
        />
        <span className="text-[0.8125rem] font-normal text-slate-500">Um por linha. Vale para os próximos envios de todos os agendamentos.</span>
      </label>
      <div>
        <Button onClick={() => save.mutate()} disabled={save.isPending || draft === null}>
          {save.isPending && <Spinner />} Salvar domínios
        </Button>
      </div>
    </DocSection>
  )
}
