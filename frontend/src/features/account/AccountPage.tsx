import { Building2, KeyRound, LogOut, Monitor } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { DocSection, PageHeader, Prop, PropList } from '@/components/ui/page'
import { PasswordInput } from '@/components/ui/password-input'
import { Segmented } from '@/components/ui/segmented'
import { Spinner } from '@/components/ui/spinner'
import { Tag, type TagTint } from '@/components/ui/tag'
import { changePassword, revokeAllSessions } from '@/features/auth/api'
import { useAuth } from '@/features/auth/auth-context'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'
import { setTheme, useTheme, type ThemeChoice } from '@/lib/theme'

const MIN_PASSWORD = 12

type PasswordErrors = { current?: string; next?: string; confirm?: string; form?: string }

type User = Extract<ReturnType<typeof useAuth>, { status: 'authenticated' }>['user']

/** Sair desta sessão (só neste navegador; “Sessões” encerra todas). */
function LogoutButton() {
  const auth = useAuth()
  const [leaving, setLeaving] = useState(false)
  return (
    <Button
      variant="secondary"
      disabled={leaving}
      onClick={async () => {
        setLeaving(true)
        await auth.logout()
      }}
    >
      {leaving ? <Spinner /> : <LogOut aria-hidden className="size-4" />} Sair
    </Button>
  )
}

/** Cor da etiqueta de cada perfil (as mesmas da tela de usuários). */
const ROLE_TINT: Record<string, TagTint> = { admin: 'red', developer: 'blue', analyst: 'green', viewer: 'yellow' }

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: 'light', label: 'Claro' },
  { value: 'dark', label: 'Escuro' },
]

/** Os dados da conta no estilo documento: organização, papel e a aparência (vale para este navegador). */
function AccountProps({ user }: { user: User }) {
  const theme = useTheme()
  return (
    <PropList>
      <Prop icon={Building2} label="Organização">
        {user.organization.name}
      </Prop>
      <Prop icon={KeyRound} label={user.roles.length > 1 ? 'Papéis' : 'Papel'}>
        {user.roles.length === 0 ? (
          <span className="text-slate-500">Nenhum papel atribuído</span>
        ) : (
          <span className="flex flex-wrap gap-1">
            {user.roles.map((role) => (
              <Tag key={role.key} tint={ROLE_TINT[role.key] ?? 'gray'}>
                {role.name}
              </Tag>
            ))}
          </span>
        )}
      </Prop>
      <Prop icon={Monitor} label="Aparência" labelId="appearance-title">
        <Segmented aria-labelledby="appearance-title" value={theme} options={THEMES} onChange={setTheme} />
      </Prop>
    </PropList>
  )
}

/** A troca de senha fica fechada até a pessoa pedir, e a senha atual nunca vem preenchida: quem
 * pegar o sistema aberto não consegue trocar a senha sem sabê-la. */
function ChangePasswordCard() {
  const [open, setOpen] = useState(false)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  // O campo só aceita digitação depois de receber o foco: o navegador não o preenche sozinho.
  const [typing, setTyping] = useState(false)
  const [errors, setErrors] = useState<PasswordErrors>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)

  function close() {
    setOpen(false)
    setCurrent('')
    setNext('')
    setConfirm('')
    setTyping(false)
    setErrors({})
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const found: PasswordErrors = {}
    if (!current) found.current = 'Informe a senha atual.'
    if (next.length < MIN_PASSWORD) found.next = `Use ao menos ${MIN_PASSWORD} caracteres.`
    if (confirm !== next) found.confirm = 'As senhas não conferem.'
    setErrors(found)
    if (Object.keys(found).length > 0) return

    setSaving(true)
    try {
      await changePassword(current, next)
      close()
      setSaved(true)
    } catch (err) {
      if (err instanceof ApiError && err.code === 'invalid_current_password') {
        setCurrent('')
        setErrors({ current: err.message })
      } else if (err instanceof ApiError && (err.code === 'weak_password' || err.code === 'same_password')) {
        setErrors({ next: err.message })
      } else {
        setErrors({ form: authErrorMessage(err) })
      }
    } finally {
      setSaving(false)
    }
  }

  return (
    <DocSection title="Senha" titleId="password-title">
        {saved && <Alert variant="success">Senha alterada. As sessões em outros dispositivos foram encerradas.</Alert>}
        {!open ? (
          <Button
            variant="secondary"
            className="self-start"
            onClick={() => {
              setSaved(false)
              setOpen(true)
            }}
          >
            Alterar senha
          </Button>
        ) : (
          <form onSubmit={handleSubmit} noValidate autoComplete="off" className="flex max-w-sm flex-col gap-4">
            {errors.form && <Alert variant="error">{errors.form}</Alert>}
            <FormField label="Senha atual" error={errors.current}>
              <PasswordInput
                name="relatai-confirmar-senha"
                autoComplete="off"
                data-1p-ignore
                data-lpignore="true"
                readOnly={!typing}
                onFocus={() => setTyping(true)}
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
              />
            </FormField>
            <FormField label="Nova senha" error={errors.next} hint={`Mínimo de ${MIN_PASSWORD} caracteres.`}>
              <PasswordInput autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
            </FormField>
            <FormField label="Confirme a nova senha" error={errors.confirm}>
              <PasswordInput autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            </FormField>
            <div className="flex gap-2">
              <Button type="submit" disabled={saving}>
                {saving && <Spinner />}
                Salvar nova senha
              </Button>
              <Button type="button" variant="secondary" onClick={close} disabled={saving}>
                Cancelar
              </Button>
            </div>
          </form>
        )}
    </DocSection>
  )
}

function SessionsCard() {
  const auth = useAuth()
  const [confirming, setConfirming] = useState(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleRevokeAll() {
    setWorking(true)
    setError(null)
    try {
      await revokeAllSessions()
      await auth.logout('Todas as sessões foram encerradas. Entre novamente.')
    } catch (err) {
      setError(authErrorMessage(err))
      setWorking(false)
    }
  }

  return (
    <DocSection
      title="Sessões"
      titleId="sessions-title"
      description="Encerra o acesso em todos os dispositivos, inclusive neste. Use se perdeu um aparelho ou suspeita de acesso indevido."
    >
        {error && <Alert variant="error">{error}</Alert>}
        {confirming ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm text-ink">Encerrar todas as sessões agora?</span>
            <Button variant="danger" onClick={handleRevokeAll} disabled={working}>
              {working && <Spinner />}
              Sim, encerrar
            </Button>
            <Button variant="secondary" onClick={() => setConfirming(false)} disabled={working}>
              Cancelar
            </Button>
          </div>
        ) : (
          <Button variant="danger" className="self-start" onClick={() => setConfirming(true)}>
            Encerrar todas as sessões
          </Button>
        )}
    </DocSection>
  )
}

export function AccountPage() {
  const auth = useAuth()
  if (auth.status !== 'authenticated') return null
  const { user } = auth

  return (
    <div className="flex flex-col gap-8">
      <PageHeader title={user.full_name} subtitle={user.email} actions={<LogoutButton />} />
      <AccountProps user={user} />
      <div>
        <ChangePasswordCard />
        <SessionsCard />
      </div>
    </div>
  )
}
