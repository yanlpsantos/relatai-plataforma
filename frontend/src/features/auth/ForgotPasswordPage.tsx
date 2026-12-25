import { MailCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router'

import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'

import { forgotPassword } from './api'
import { DevMailboxNotice } from './DevMailboxNotice'
import { authErrorMessage } from './errors'

const backToLogin = (
  <Link className="font-medium text-brand-700 hover:underline" to="/login">
    Voltar para o login
  </Link>
)

export function ForgotPasswordPage() {
  const location = useLocation()
  const initialEmail = (location.state as { email?: unknown } | null)?.email
  const [email, setEmail] = useState(typeof initialEmail === 'string' ? initialEmail : '')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [sentTo, setSentTo] = useState<string | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      await forgotPassword(email.trim())
      setSentTo(email.trim())
    } catch (err) {
      setError(authErrorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  if (sentTo) {
    return (
      <AuthLayout title="Verifique seu e-mail" footer={backToLogin}>
        <div className="flex flex-col items-center gap-3 text-center">
          <MailCheck aria-hidden className="size-10 text-brand-600" />
          <p className="text-sm text-slate-700">
            Se houver uma conta com <strong className="wrap-anywhere">{sentTo}</strong>, enviamos um link para
            redefinir a senha. Ele vale por 60 minutos e só pode ser usado uma vez.
          </p>
          <p className="text-xs text-slate-500">Não encontrou? Confira a caixa de spam.</p>
        </div>
        <DevMailboxNotice />
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Esqueci minha senha"
      description="Informe o e-mail da sua conta e enviaremos um link para criar uma nova senha."
      footer={backToLogin}
    >
      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
        {error && <Alert variant="error">{error}</Alert>}
        <FormField label="E-mail">
          <Input type="email" autoComplete="email" autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        </FormField>
        <Button type="submit" disabled={submitting || !email.includes('@')} className="w-full">
          {submitting && <Spinner />}
          Enviar link
        </Button>
      </form>
    </AuthLayout>
  )
}
