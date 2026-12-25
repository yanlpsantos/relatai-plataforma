import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Activity, Clock, KeyRound, Mail, RotateCcw, UserCheck, UserCog, UserPlus, UserRound, UserX, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { ROW, TABLE, Td, Th } from '@/components/ui/data-table'
import { Dialog } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/page'
import { RowMenu, type RowMenuItem } from '@/components/ui/row-menu'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { Tag, type TagTint } from '@/components/ui/tag'
import { DevMailboxNotice } from '@/features/auth/DevMailboxNotice'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'
import { formatDateTime, timeAgo } from '@/lib/time'
import { cn } from '@/lib/utils'

import {
  cancelInvitation,
  changeRole,
  inviteMember,
  resendInvitation,
  setActive,
  useMembers,
  useRoles,
  userKeys,
  type Member,
  type RoleOption,
} from './api'

const problemOf = (error: unknown) => (error instanceof ApiError && error.status < 500 ? error.message : authErrorMessage(error))

const STATUS: Record<Member['status'], { label: string; tint: TagTint }> = {
  active: { label: 'Ativo', tint: 'green' },
  invited: { label: 'Convite enviado', tint: 'blue' },
  invite_expired: { label: 'Convite vencido', tint: 'yellow' },
  inactive: { label: 'Desativado', tint: 'gray' },
}

/** Cor da etiqueta de cada papel (a mesma em Minha conta). */
const ROLE_TINT: Record<string, TagTint> = { admin: 'red', developer: 'blue', analyst: 'green', viewer: 'yellow' }

function initials(name: string): string {
  const parts = name.split(/\s+/).filter(Boolean)
  return ((parts[0]?.[0] ?? '') + (parts.length > 1 ? (parts.at(-1)?.[0] ?? '') : '')).toUpperCase()
}

function roleNames(member: Member): string {
  return member.roles.map((role) => role.name).join(', ') || 'Sem papel'
}

function activity(member: Member): string {
  if (member.status === 'invited' && member.invited_at && member.invite_expires_at)
    return `Enviado ${timeAgo(member.invited_at)} · o link vale até ${formatDateTime(member.invite_expires_at)}`
  if (member.status === 'invite_expired') return 'O link do convite venceu: reenvie o convite'
  return member.last_login_at ? `Último acesso ${timeAgo(member.last_login_at)}` : 'Ainda não entrou'
}

function RoleHint({ roles, value }: { roles: RoleOption[]; value: string }) {
  const role = roles.find((r) => r.key === value)
  return role?.description ? <span>{role.description}</span> : null
}

function InviteDialog({ roles, onDone, onClose }: { roles: RoleOption[]; onDone: (text: string) => void; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  // Começa no papel mais restrito: dar mais acesso é uma escolha consciente.
  const [role, setRole] = useState(roles.find((r) => r.key === 'viewer')?.key ?? roles.at(-1)?.key ?? '')
  const send = useMutation({
    mutationFn: () => inviteMember({ full_name: name, email, role }),
    onSuccess: (member) => {
      void queryClient.invalidateQueries({ queryKey: userKeys.members })
      onDone(`Convite enviado para ${member.email}. O link vale por 7 dias.`)
      onClose()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (name.trim() && email.trim() && role) send.mutate()
  }
  return (
    <Dialog
      title="Convidar pessoa"
      description="Ela recebe um e-mail com um link para criar a própria senha."
      onClose={send.isPending ? undefined : onClose}
    >
      <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
        <FormField label="Nome">
          <Input value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" maxLength={200} required />
        </FormField>
        <FormField label="E-mail">
          <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" maxLength={320} required />
        </FormField>
        <FormField label="Papel" hint={<RoleHint roles={roles} value={role} />}>
          <Select value={role} onChange={(e) => setRole(e.target.value)}>
            {roles.map((r) => (
              <option key={r.key} value={r.key}>
                {r.name}
              </option>
            ))}
          </Select>
        </FormField>
        {send.isError && <Alert variant="error">{problemOf(send.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={send.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={!name.trim() || !email.trim() || !role || send.isPending}>
            {send.isPending ? <Spinner /> : <Mail aria-hidden className="size-4" />} Enviar convite
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

function RoleDialog({
  member,
  roles,
  onDone,
  onClose,
}: {
  member: Member
  roles: RoleOption[]
  onDone: (text: string) => void
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const [role, setRole] = useState(member.roles[0]?.key ?? '')
  const save = useMutation({
    mutationFn: () => changeRole(member.id, role),
    onSuccess: (changed) => {
      void queryClient.invalidateQueries({ queryKey: userKeys.members })
      onDone(`${changed.full_name} agora é ${roleNames(changed)}.`)
      onClose()
    },
  })
  return (
    <Dialog title="Trocar papel" description={member.full_name} onClose={save.isPending ? undefined : onClose}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (role) save.mutate()
        }}
      >
        <fieldset className="flex flex-col gap-2">
          <legend className="sr-only">Papel</legend>
          {roles.map((r) => (
            <label
              key={r.key}
              className={cn(
                'flex cursor-pointer gap-3 rounded-xl border p-3 text-sm',
                role === r.key ? 'border-slate-950 bg-slate-50' : 'border-slate-200 hover:bg-slate-50',
              )}
            >
              <input type="radio" name="role" value={r.key} checked={role === r.key} onChange={() => setRole(r.key)} className="mt-0.5 size-4 accent-slate-950" />
              <span>
                <span className="block font-medium text-slate-950">{r.name}</span>
                {r.description && <span className="block text-slate-500">{r.description}</span>}
              </span>
            </label>
          ))}
        </fieldset>
        <p className="text-xs text-slate-500">Vale na hora, também para quem está com o RelatAI aberto.</p>
        {save.isError && <Alert variant="error">{problemOf(save.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={!role || role === member.roles[0]?.key || save.isPending}>
            {save.isPending && <Spinner />} Salvar
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

type Confirm = { kind: 'deactivate' | 'cancel'; member: Member }

function ConfirmDialog({ confirm, onDone, onClose }: { confirm: Confirm; onDone: (text: string) => void; onClose: () => void }) {
  const queryClient = useQueryClient()
  const { kind, member } = confirm
  const run = useMutation({
    mutationFn: async () => {
      if (kind === 'cancel') await cancelInvitation(member.id)
      else await setActive(member.id, false)
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: userKeys.members })
      onDone(kind === 'cancel' ? `Convite de ${member.email} cancelado.` : `Acesso de ${member.full_name} desativado.`)
      onClose()
    },
  })
  return (
    <Dialog
      title={kind === 'cancel' ? 'Cancelar convite?' : 'Desativar pessoa?'}
      description={
        kind === 'cancel'
          ? `O link enviado para ${member.email} deixa de valer.`
          : `${member.full_name} sai na hora de todos os aparelhos e não consegue mais entrar. Os relatórios que criou continuam. Dá para reativar depois.`
      }
      onClose={run.isPending ? undefined : onClose}
    >
      {run.isError && <Alert variant="error">{problemOf(run.error)}</Alert>}
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose} disabled={run.isPending}>
          Voltar
        </Button>
        <Button variant="danger" onClick={() => run.mutate()} disabled={run.isPending}>
          {run.isPending && <Spinner />} {kind === 'cancel' ? 'Cancelar convite' : 'Desativar'}
        </Button>
      </div>
    </Dialog>
  )
}

function MemberRow({
  member,
  onRole,
  onConfirm,
  onQuick,
}: {
  member: Member
  onRole: () => void
  onConfirm: (kind: Confirm['kind']) => void
  onQuick: (action: 'resend' | 'activate') => void
}) {
  const status = STATUS[member.status]
  const pending = member.status === 'invited' || member.status === 'invite_expired'
  const icon = (Icon: typeof Mail) => <Icon aria-hidden className="size-4 text-slate-500" />
  const items: RowMenuItem[] = [
    ...(pending ? [{ label: 'Reenviar convite', icon: icon(RotateCcw), onSelect: () => onQuick('resend') }] : []),
    ...(member.status === 'inactive' ? [{ label: 'Reativar', icon: icon(UserCheck), onSelect: () => onQuick('activate') }] : []),
    { label: 'Trocar papel…', icon: icon(UserCog), onSelect: onRole },
    ...(pending
      ? [{ label: 'Cancelar convite', icon: <X aria-hidden className="size-4" />, danger: true, onSelect: () => onConfirm('cancel') }]
      : []),
    ...(member.status === 'active'
      ? [{ label: 'Desativar', icon: <UserX aria-hidden className="size-4" />, danger: true, onSelect: () => onConfirm('deactivate') }]
      : []),
  ]
  return (
    <tr className={ROW}>
      <Td>
        <span className="flex items-center gap-2.5">
          <span
            aria-hidden
            className={cn(
              'flex size-[1.875rem] shrink-0 items-center justify-center rounded-lg border border-slate-200 text-[11px] font-semibold',
              member.status === 'inactive' ? 'bg-slate-100 text-slate-400' : 'bg-slate-50 text-slate-950',
            )}
          >
            {initials(member.full_name)}
          </span>
          <span className="min-w-0">
            <span className={cn('font-medium', member.status === 'inactive' ? 'text-slate-500' : 'text-slate-950')}>{member.full_name}</span>
            {member.is_you && <span className="text-slate-500"> (você)</span>}
            <span className="block max-w-72 truncate text-[0.8125rem] text-slate-500">{member.email}</span>
          </span>
        </span>
      </Td>
      <Td>
        <span className="flex flex-wrap gap-1">
          {member.roles.length === 0 ? (
            <span className="text-slate-500">Sem papel</span>
          ) : (
            member.roles.map((role) => (
              <Tag key={role.key} tint={ROLE_TINT[role.key] ?? 'gray'}>
                {role.name}
              </Tag>
            ))
          )}
        </span>
      </Td>
      <Td className="hidden sm:table-cell">
        <Tag tint={status.tint}>{status.label}</Tag>
      </Td>
      <Td className="hidden text-[0.8125rem] text-slate-500 md:table-cell">{activity(member)}</Td>
      <Td className="w-12 text-right">{!member.is_you && <RowMenu label={`Ações de ${member.full_name}`} items={items} />}</Td>
    </tr>
  )
}

export function UsersPage() {
  const queryClient = useQueryClient()
  const members = useMembers()
  const roles = useRoles()
  const [notice, setNotice] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [inviting, setInviting] = useState(false)
  const [editing, setEditing] = useState<Member | null>(null)
  const [confirm, setConfirm] = useState<Confirm | null>(null)

  const done = (text: string) => {
    setProblem(null)
    setNotice(text)
  }
  const quick = useMutation({
    mutationFn: ({ member, action }: { member: Member; action: 'resend' | 'activate' }) =>
      action === 'resend' ? resendInvitation(member.id) : setActive(member.id, true),
    onSuccess: (member, { action }) => {
      void queryClient.invalidateQueries({ queryKey: userKeys.members })
      done(action === 'resend' ? `Convite reenviado para ${member.email}. O link anterior deixou de valer.` : `${member.full_name} pode entrar de novo.`)
    },
    onError: (error) => {
      setNotice(null)
      setProblem(problemOf(error))
    },
  })

  const list = members.data ?? []
  const counts = {
    active: list.filter((m) => m.status === 'active').length,
    pending: list.filter((m) => m.status === 'invited' || m.status === 'invite_expired').length,
  }

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title="Usuários"
        subtitle="Quem usa o RelatAI na empresa e o que cada pessoa pode fazer."
        actions={
          <Button onClick={() => setInviting(true)} disabled={!roles.data}>
            <UserPlus aria-hidden className="size-4" /> Convidar pessoa
          </Button>
        }
      />

      {notice && (
        <div className="flex flex-col gap-2">
          <Alert variant="success">{notice}</Alert>
          {notice.startsWith('Convite') && <DevMailboxNotice />}
        </div>
      )}
      {problem && <Alert variant="error">{problem}</Alert>}

      {members.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Carregando…
        </div>
      ) : members.isError ? (
        <Alert variant="error">{authErrorMessage(members.error)}</Alert>
      ) : (
        <div className="flex flex-col gap-2">
          <p className="text-[0.8125rem] text-slate-500">
            {counts.active} {counts.active === 1 ? 'pessoa ativa' : 'pessoas ativas'}
            {counts.pending > 0 && ` · ${counts.pending} ${counts.pending === 1 ? 'convite pendente' : 'convites pendentes'}`}
          </p>
          <div className="overflow-x-auto">
            <table aria-label="Pessoas" className={TABLE}>
              <thead>
                <tr>
                  <Th icon={UserRound}>Pessoa</Th>
                  <Th icon={KeyRound}>Papel</Th>
                  <Th icon={Activity} className="hidden sm:table-cell">
                    Situação
                  </Th>
                  <Th icon={Clock} className="hidden md:table-cell">
                    Último acesso
                  </Th>
                  <Th className="w-12">
                    <span className="sr-only">Ações</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {list.map((member) => (
                  <MemberRow
                    key={member.id}
                    member={member}
                    onRole={() => setEditing(member)}
                    onConfirm={(kind) => setConfirm({ kind, member })}
                    onQuick={(action) => quick.mutate({ member, action })}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {inviting && roles.data && <InviteDialog roles={roles.data} onDone={done} onClose={() => setInviting(false)} />}
      {editing && roles.data && <RoleDialog member={editing} roles={roles.data} onDone={done} onClose={() => setEditing(null)} />}
      {confirm && <ConfirmDialog confirm={confirm} onDone={done} onClose={() => setConfirm(null)} />}
    </div>
  )
}
