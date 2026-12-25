import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { PasswordInput } from '@/components/ui/password-input'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'
import { takeTokenFromHash } from '@/lib/url'

import { acceptInvitation, checkInvitation, type InvitationInfo } from './api'

const MIN_PASSWORD = 12

type State = { kind: 'checking' } | { kind: 'invalid' } | ({ kind: 'form'; token: string } & InvitationInfo)
type Errors = { password?: string; confirm?: string; form?: string }

/** O link do e-mail de convite: a pessoa cria a senha e depois entra. */
export function AcceptInvitationPage() {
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
    checkInvitation(token)
      .then((info) => setState({ kind: 'form', token, ...info }))
      .catch(() => setState({ kind: 'invalid' }))
  }, [])

  if (state.kind === 'checking') {
    return (
      <AuthLayout title="Convite">
        <div role="status" className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Verificando o convite…
        </div>
      </AuthLayout>
    )
  }

  if (state.kind === 'invalid') {
    return (
      <AuthLayout
        title="Convite inválido ou vencido"
        footer={
          <Link className="font-medium text-brand-700 hover:underline" to="/login">
            Ir para o login
          </Link>
        }
      >
        <Alert variant="error">
          Este convite não vale mais. Ele vence em 7 dias, só pode ser usado uma vez e deixa de valer quando um novo é
          enviado. Peça um novo convite a quem convidou você.
        </Alert>
      </AuthLayout>
    )
  }

  const { token, email, full_name: name, organization_name: organization } = state

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const found: Errors = {}
    if (password.length < MIN_PASSWORD) found.password = `Use ao menos ${MIN_PASSWORD} caracteres.`
    if (confirm !== password) found.confirm = 'As senhas não conferem.'
    setErrors(found)
    if (Object.keys(found).length > 0) return

    setSubmitting(true)
    try {
      await acceptInvitation(token, password)
      navigate('/login', { replace: true, state: { email, notice: 'Senha criada. Entre com o seu e-mail e a nova senha.' } })
    } catch (err) {
      if (err instanceof ApiError && err.code === 'invalid_link') setState({ kind: 'invalid' })
      else if (err instanceof ApiError && err.code === 'weak_password') setErrors({ password: err.message })
      else setErrors({ form: authErrorMessage(err) })
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout
      title={`Boas-vindas, ${name.split(' ')[0]}`}
      description={
        <>
          Seu convite é para usar o RelatAI na empresa <strong>{organization}</strong>. Crie a sua senha para entrar.
        </>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
        <p className="text-sm text-slate-600">
          Conta: <strong className="wrap-anywhere">{email}</strong>
        </p>
        {/* Ajuda gerenciadores de senha a associar a senha à conta certa. */}
        <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />
        {errors.form && <Alert variant="error">{errors.form}</Alert>}
        <FormField
          label="Senha"
          error={errors.password}
          hint={`Mínimo de ${MIN_PASSWORD} caracteres. Uma frase longa é mais segura que símbolos.`}
        >
          <PasswordInput autoComplete="new-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
        </FormField>
        <FormField label="Confirme a senha" error={errors.confirm}>
          <PasswordInput autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </FormField>
        <Button type="submit" disabled={submitting} className="w-full">
          {submitting && <Spinner />}
          Criar senha
        </Button>
      </form>
    </AuthLayout>
  )
}
