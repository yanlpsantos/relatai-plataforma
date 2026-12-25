import { ExternalLink } from 'lucide-react'

import { Alert } from '@/components/ui/alert'

import { useAuthConfig } from './hooks'

/**
 * Em desenvolvimento os e-mails ficam presos no Mailpit e nunca chegam a caixas reais.
 * O backend só informa o endereço da caixa local quando RELATAI_ENV=development.
 */
export function DevMailboxNotice() {
  const config = useAuthConfig()
  const url = config.data?.dev_mailbox_url
  if (!url) return null
  return (
    <Alert variant="info" className="text-left">
      <strong>Ambiente de desenvolvimento:</strong> os e-mails não saem para a internet.{' '}
      <a href={url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium underline">
        Abrir a caixa de entrada local
        <ExternalLink aria-hidden className="size-3" />
      </a>
    </Alert>
  )
}
