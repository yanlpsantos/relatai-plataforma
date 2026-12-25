import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router'

import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { PasswordInput } from '@/components/ui/password-input'
import { FullPageSpinner, Spinner } from '@/components/ui/spinner'
import { ApiError } from '@/lib/api'

import { useAuth } from './auth-context'
import { useAuthConfig } from './hooks'
import { ResendVerificationButton } from './ResendVerificationButton'

interface LoginLocationState {
  email?: unknown
  notice?: unknown
}

function loginErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422) return 'Informe e-mail e senha.'
    if (error.status < 500) return error.message
  }
  return 'Não foi possível entrar agora. Tente novamente em instantes.'
}

export function LoginPage() {
  const auth = useAuth()
  const config = useAuthConfig()
  const location = useLocation()
  const state = (location.state ?? {}) as LoginLocationState
  const notice =
    typeof state.notice === 'string' ? state.notice : auth.status === 'anonymous' ? (auth.notice ?? null) : null

  const [email, setEmail] = useState(typeof state.email === 'string' ? state.email : '')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<ApiError | Error | null>(null)
  const [submitting, setSubmitting] = useState(false)

  if (auth.status === 'loading') return <FullPageSpinner label="Carregando sessão…" />
  // Depois de entrar, sempre a tela inicial (mesmo vindo de outra página).
  if (auth.status === 'authenticated') return <Navigate to="/" replace />

  const notVerified = error instanceof ApiError && error.code === 'email_not_verified'

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      await auth.login(email.trim(), password)
    } catch (err) {
      setError(err instanceof Error ? err : new Error(String(err)))
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout
      title="Entrar"
      hideTitle
      footer={
        config.data?.signup_enabled && (
          <>
            Ainda não tem conta?{' '}
            <Link className="font-medium text-brand-700 hover:underline" to="/cadastro">
              Criar conta
            </Link>
          </>
        )
      }
    >
      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
        {notice && !error && <Alert variant="success">{notice}</Alert>}
        {error && <Alert variant="error">{loginErrorMessage(error)}</Alert>}
        {notVerified && <ResendVerificationButton email={email.trim()} />}

        <FormField label="E-mail">
          <Input
            type="email"
            autoComplete="username"
            autoFocus={!email}
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </FormField>
        <FormField
          label="Senha"
          action={
            <Link
              to="/esqueci-senha"
              state={{ email: email.trim() }}
              className="text-xs font-medium text-brand-700 hover:underline"
            >
              Esqueci minha senha
            </Link>
          }
        >
          <PasswordInput
            autoComplete="current-password"
            autoFocus={Boolean(email)}
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </FormField>

        <Button type="submit" disabled={submitting || !email || !password} className="mt-2 w-full">
          {submitting && <Spinner />}
          {submitting ? 'Entrando…' : 'Entrar'}
        </Button>
      </form>
    </AuthLayout>
  )
}
