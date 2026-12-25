import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { PasswordInput } from '@/components/ui/password-input'
import { Spinner } from '@/components/ui/spinner'
import { ApiError } from '@/lib/api'
import { takeTokenFromHash } from '@/lib/url'

import { checkResetToken, resetPassword } from './api'
import { authErrorMessage } from './errors'

const MIN_PASSWORD = 12

type State = { kind: 'checking' } | { kind: 'invalid' } | { kind: 'form'; token: string; email: string }
type Errors = { password?: string; confirm?: string; form?: string }

export function ResetPasswordPage() {
  const navigate = useNavigate()
  const started = useRef(false)
  const [state, setState] = useState<State>({ kind: 'checking' })
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (started.current) return // StrictMode monta duas vezes em desenvolvimento
    started.current = true
    const token = takeTokenFromHash()
    if (!token) {
      queueMicrotask(() => setState({ kind: 'invalid' }))
      return
    }
    checkResetToken(token)
      .then(({ email }) => setState({ kind: 'form', token, email }))
      .catch(() => setState({ kind: 'invalid' }))
  }, [])

  if (state.kind === 'checking') {
    return (
      <AuthLayout title="Redefinir senha">
        <div role="status" className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Verificando o link…
        </div>
      </AuthLayout>
    )
  }

  if (state.kind === 'invalid') {
    return (
      <AuthLayout
        title="Link inválido ou expirado"
        footer={
          <Link className="font-medium text-brand-700 hover:underline" to="/login">
            Voltar para o login
          </Link>
        }
      >
        <Alert variant="error">
          Este link de redefinição não vale mais. Ele expira em 60 minutos, só pode ser usado uma vez e é substituído
          quando um novo é pedido.
        </Alert>
        <Button className="w-full" onClick={() => navigate('/esqueci-senha')}>
          Pedir um novo link
        </Button>
      </AuthLayout>
    )
  }

  const { token, email } = state

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const found: Errors = {}
    if (password.length < MIN_PASSWORD) found.password = `Use ao menos ${MIN_PASSWORD} caracteres.`
    if (confirm !== password) found.confirm = 'As senhas não conferem.'
    setErrors(found)
    if (Object.keys(found).length > 0) return

    setSubmitting(true)
    try {
      await resetPassword(token, password)
      navigate('/login', { replace: true, state: { email, notice: 'Senha redefinida. Entre com a nova senha.' } })
    } catch (err) {
      if (err instanceof ApiError && err.code === 'invalid_link') setState({ kind: 'invalid' })
      else if (err instanceof ApiError && err.code === 'weak_password') setErrors({ password: err.message })
      else setErrors({ form: authErrorMessage(err) })
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout
      title="Criar nova senha"
      description={
        <>
          Conta: <strong className="wrap-anywhere">{email}</strong>
        </>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
        {/* Ajuda gerenciadores de senha a associar a nova senha à conta certa. */}
        <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />
        {errors.form && <Alert variant="error">{errors.form}</Alert>}
        <FormField
          label="Nova senha"
          error={errors.password}
          hint={`Mínimo de ${MIN_PASSWORD} caracteres. Uma frase longa é mais segura que símbolos.`}
        >
          <PasswordInput
            autoComplete="new-password"
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </FormField>
        <FormField label="Confirme a nova senha" error={errors.confirm}>
          <PasswordInput autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </FormField>
        <Alert>Ao salvar, todas as sessões abertas desta conta serão encerradas.</Alert>
        <Button type="submit" disabled={submitting} className="w-full">
          {submitting && <Spinner />}
          Salvar nova senha
        </Button>
      </form>
    </AuthLayout>
  )
}
