import { CircleCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { takeTokenFromHash } from '@/lib/url'

import { verifyEmail, type VerifyEmailResult } from './api'
import { authErrorMessage } from './errors'
import { ResendVerificationButton } from './ResendVerificationButton'

type State =
  | { kind: 'verifying' }
  | { kind: 'success'; result: VerifyEmailResult }
  | { kind: 'error'; message: string }

const LINK_PROBLEM = 'Este link é inválido ou expirou. Informe seu e-mail para receber um novo.'

export function VerifyEmailPage() {
  const navigate = useNavigate()
  const started = useRef(false)
  const [state, setState] = useState<State>({ kind: 'verifying' })
  const [email, setEmail] = useState('')

  useEffect(() => {
    if (started.current) return // StrictMode monta duas vezes em desenvolvimento
    started.current = true
    const token = takeTokenFromHash()
    if (!token) {
      queueMicrotask(() => setState({ kind: 'error', message: LINK_PROBLEM }))
      return
    }
    verifyEmail(token)
      .then((result) => setState({ kind: 'success', result }))
      .catch((err: unknown) => setState({ kind: 'error', message: authErrorMessage(err, LINK_PROBLEM) }))
  }, [])

  if (state.kind === 'verifying') {
    return (
      <AuthLayout title="Confirmando seu e-mail">
        <div role="status" className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Só um instante…
        </div>
      </AuthLayout>
    )
  }

  if (state.kind === 'success') {
    const { email: verified, status } = state.result
    return (
      <AuthLayout title={status === 'verified' ? 'E-mail confirmado' : 'E-mail já confirmado'}>
        <div className="flex flex-col items-center gap-3 text-center">
          <CircleCheck aria-hidden className="size-10 text-emerald-600" />
          <p className="text-sm text-slate-700">
            Sua conta <strong className="wrap-anywhere">{verified}</strong> está ativa. Entre com sua senha para começar.
          </p>
        </div>
        <Button
          className="w-full"
          onClick={() => navigate('/login', { state: { email: verified, notice: 'E-mail confirmado. Entre com sua senha.' } })}
        >
          Ir para o login
        </Button>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Não foi possível confirmar"
      footer={
        <Link className="font-medium text-brand-700 hover:underline" to="/login">
          Voltar para o login
        </Link>
      }
    >
      <Alert variant="error">{state.message}</Alert>
      <FormField label="Seu e-mail">
        <Input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
      </FormField>
      <ResendVerificationButton email={email.includes('@') ? email.trim() : ''} />
    </AuthLayout>
  )
}
