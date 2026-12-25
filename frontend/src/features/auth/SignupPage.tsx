import { MailCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, Navigate } from 'react-router'

import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { PasswordInput } from '@/components/ui/password-input'
import { FullPageSpinner, Spinner } from '@/components/ui/spinner'
import { ApiError } from '@/lib/api'

import { signup } from './api'
import { useAuth } from './auth-context'
import { DevMailboxNotice } from './DevMailboxNotice'
import { authErrorMessage } from './errors'
import { useAuthConfig } from './hooks'
import { ResendVerificationButton } from './ResendVerificationButton'

const MIN_PASSWORD = 12

type Fields = 'full_name' | 'email' | 'organization_name' | 'password' | 'confirm'
type FieldErrors = Partial<Record<Fields, string>>

export function SignupPage() {
  const auth = useAuth()
  const config = useAuthConfig()
  const [values, setValues] = useState({ full_name: '', email: '', organization_name: '', password: '', confirm: '' })
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [sentTo, setSentTo] = useState<string | null>(null)

  if (auth.status === 'authenticated') return <Navigate to="/" replace />
  if (config.isPending) return <FullPageSpinner label="Carregando…" />

  if (config.data && !config.data.signup_enabled) {
    return (
      <AuthLayout title="Cadastro indisponível" footer={<Link className="font-medium text-brand-700 hover:underline" to="/login">Voltar para o login</Link>}>
        <Alert>O cadastro público está desabilitado nesta instalação. Peça um convite ao administrador da sua organização.</Alert>
      </AuthLayout>
    )
  }

  if (sentTo) {
    return (
      <AuthLayout
        title="Confirme seu e-mail"
        footer={<Link className="font-medium text-brand-700 hover:underline" to="/login">Voltar para o login</Link>}
      >
        <div className="flex flex-col items-center gap-3 text-center">
          <MailCheck aria-hidden className="size-10 text-brand-600" />
          <p className="text-sm text-slate-700">
            Enviamos as instruções para <strong className="wrap-anywhere">{sentTo}</strong>. Abra o link do e-mail para ativar
            sua conta.
          </p>
          <p className="text-xs text-slate-500">Não encontrou? Confira a caixa de spam ou peça um novo envio.</p>
        </div>
        <DevMailboxNotice />
        <ResendVerificationButton email={sentTo} />
      </AuthLayout>
    )
  }

  function update(field: Fields, value: string) {
    setValues((v) => ({ ...v, [field]: value }))
    setFieldErrors((e) => ({ ...e, [field]: undefined }))
  }

  function validate(): FieldErrors {
    const errors: FieldErrors = {}
    if (values.full_name.trim().length < 2) errors.full_name = 'Informe seu nome completo.'
    if (!values.email.includes('@')) errors.email = 'Informe um e-mail válido.'
    if (values.organization_name.trim().length < 2) errors.organization_name = 'Informe o nome da empresa.'
    if (values.password.length < MIN_PASSWORD) errors.password = `Use ao menos ${MIN_PASSWORD} caracteres.`
    if (values.confirm !== values.password) errors.confirm = 'As senhas não conferem.'
    return errors
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    const errors = validate()
    setFieldErrors(errors)
    if (Object.keys(errors).length > 0) return

    setSubmitting(true)
    try {
      await signup({
        full_name: values.full_name.trim(),
        email: values.email.trim(),
        organization_name: values.organization_name.trim(),
        password: values.password,
      })
      setSentTo(values.email.trim().toLowerCase())
    } catch (err) {
      if (err instanceof ApiError && err.code === 'weak_password') setFieldErrors({ password: err.message })
      else if (err instanceof ApiError && err.code === 'invalid_email') setFieldErrors({ email: err.message })
      else setFormError(authErrorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout
      title="Criar conta"
      description="Cadastre sua empresa. Você será o administrador e poderá convidar sua equipe depois."
      footer={
        <>
          Já tem conta?{' '}
          <Link className="font-medium text-brand-700 hover:underline" to="/login">
            Entrar
          </Link>
        </>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
        {formError && <Alert variant="error">{formError}</Alert>}
        <FormField label="Nome completo" error={fieldErrors.full_name}>
          <Input autoComplete="name" value={values.full_name} onChange={(e) => update('full_name', e.target.value)} />
        </FormField>
        <FormField label="E-mail corporativo" error={fieldErrors.email}>
          <Input type="email" autoComplete="email" value={values.email} onChange={(e) => update('email', e.target.value)} />
        </FormField>
        <FormField label="Nome da empresa" error={fieldErrors.organization_name}>
          <Input
            autoComplete="organization"
            value={values.organization_name}
            onChange={(e) => update('organization_name', e.target.value)}
          />
        </FormField>
        <FormField
          label="Senha"
          error={fieldErrors.password}
          hint={`Mínimo de ${MIN_PASSWORD} caracteres. Uma frase longa é mais segura que símbolos.`}
        >
          <PasswordInput autoComplete="new-password" value={values.password} onChange={(e) => update('password', e.target.value)} />
        </FormField>
        <FormField label="Confirme a senha" error={fieldErrors.confirm}>
          <PasswordInput autoComplete="new-password" value={values.confirm} onChange={(e) => update('confirm', e.target.value)} />
        </FormField>
        <Button type="submit" disabled={submitting} className="mt-2 w-full">
          {submitting && <Spinner />}
          {submitting ? 'Criando conta…' : 'Criar conta'}
        </Button>
      </form>
    </AuthLayout>
  )
}
