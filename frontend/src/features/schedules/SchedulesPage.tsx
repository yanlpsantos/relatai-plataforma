import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Calendar, CalendarClock, CircleAlert, Clock, Download, FileText, Pencil, Plus, Send, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { ROW, TABLE, Td, Th } from '@/components/ui/data-table'
import { Dialog } from '@/components/ui/dialog'
import { PageHeader } from '@/components/ui/page'
import { RowMenu, type RowMenuItem } from '@/components/ui/row-menu'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { Tag } from '@/components/ui/tag'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { formatCode } from '@/features/reports/code'
import { ApiError } from '@/lib/api'
import { timeAgo } from '@/lib/time'
import { cn } from '@/lib/utils'

import {
  deleteSchedule,
  formatRun,
  runSchedule,
  runText,
  scheduleKeys,
  setScheduleActive,
  useSchedules,
  useWorkerStatus,
  type Schedule,
  type WorkerStatus,
} from './api'
import { EmailDomainsCard } from './EmailDomainsCard'

const problemOf = (error: unknown) => (error instanceof ApiError && error.status < 500 ? error.message : authErrorMessage(error))

/** O robô que roda os agendamentos (a tela consulta de 15 em 15 segundos): só aparece quando está
 * desligado, porque aí nada agendado roda. */
function RobotStatus({ status }: { status: WorkerStatus }) {
  if (status.online) return null
  return (
    <div role="status" className="flex items-start gap-3 rounded-xl bg-tag-yellow-bg px-4 py-3 text-sm text-tag-yellow">
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>
        <strong className="font-medium">Robô de envios desligado.</strong> Enquanto ele estiver desligado, nada agendado
        roda. Avise o administrador do sistema.
        {status.last_seen_at && <span className="block">Último sinal {timeAgo(status.last_seen_at)}.</span>}
      </span>
    </div>
  )
}

const FORMAT_LABEL = { pdf: 'PDF', excel: 'Excel' } as const
const FORMAT_TINT = { pdf: 'red', excel: 'green' } as const

function lastRunText(schedule: Schedule): { text: string; failed: boolean } | null {
  const run = schedule.last_run
  if (!run) return null
  const failed = run.status === 'failed' || run.status === 'email_failed'
  const busy = run.status === 'queued' || run.status === 'running' || run.status === 'sending'
  const when = !busy && run.at ? ` ${timeAgo(run.at)}` : ''
  const why = failed && run.error ? ` — ${run.error}` : ''
  return { text: `Último: ${runText(run.status).toLowerCase()}${when}${why}`, failed }
}

/** Uma linha da tabela: relatório (e o que aconteceu no último envio), quando, formato, próximo e o
 * liga/desliga; as demais ações no “⋯”. */
function ScheduleRow({
  schedule,
  onToggle,
  onDelete,
  onRunNow,
}: {
  schedule: Schedule
  onToggle: () => void
  onDelete: () => void
  onRunNow: () => void
}) {
  const navigate = useNavigate()
  const last = lastRunText(schedule)
  const items: RowMenuItem[] = [
    { label: 'Editar', icon: <Pencil aria-hidden className="size-4 text-slate-500" />, onSelect: () => navigate(`/agendamentos/${schedule.id}`) },
    { label: 'Enviar agora', icon: <Send aria-hidden className="size-4 text-slate-500" />, onSelect: onRunNow },
    { label: 'Excluir', icon: <Trash2 aria-hidden className="size-4" />, danger: true, onSelect: onDelete },
  ]
  const recipients = schedule.recipients.length
  return (
    <tr className={ROW}>
      <Td>
        <span className={cn('font-medium', schedule.active ? 'text-slate-950' : 'text-slate-500')}>
          <span className="font-mono text-[0.8125rem] text-slate-500">{formatCode(schedule.report.code)}</span> {schedule.report.name}
        </span>
        <span className="mt-0.5 block text-[0.8125rem] text-slate-500">
          {[
            `${recipients} ${recipients === 1 ? 'destinatário' : 'destinatários'}`,
            schedule.report.folder,
            schedule.created_by && `criado por ${schedule.created_by.full_name}`,
          ]
            .filter(Boolean)
            .join(' · ')}
        </span>
        {schedule.paused_reason && <span className="block text-[0.8125rem] text-tag-yellow">{schedule.paused_reason}</span>}
        {last && <span className={cn('block text-[0.8125rem]', last.failed ? 'text-tag-red' : 'text-slate-500')}>{last.text}</span>}
      </Td>
      <Td className="hidden md:table-cell">{schedule.description}</Td>
      <Td className="hidden sm:table-cell">
        <span className="flex flex-wrap gap-1">
          {schedule.formats.map((format) => (
            <Tag key={format} tint={FORMAT_TINT[format]}>
              {FORMAT_LABEL[format]}
            </Tag>
          ))}
        </span>
      </Td>
      <Td className="hidden whitespace-nowrap text-slate-500 lg:table-cell">
        {schedule.active ? (schedule.next_run_at ? formatRun(schedule.next_run_at) : '—') : 'Pausado'}
      </Td>
      <Td>
        <span className="flex items-center justify-end gap-1">
          {schedule.can_edit ? (
            <>
              <Switch checked={schedule.active} onChange={onToggle} aria-label={`Ligar ou pausar o envio de ${schedule.report.name}`} />
              <RowMenu label={`Ações do agendamento de ${schedule.report.name}`} items={items} />
            </>
          ) : (
            <span className="text-[0.8125rem] text-slate-500">{schedule.active ? 'Ligado' : 'Pausado'}</span>
          )}
        </span>
      </Td>
    </tr>
  )
}

function DeleteDialog({ schedule, onDone, onClose }: { schedule: Schedule; onDone: (text: string) => void; onClose: () => void }) {
  const queryClient = useQueryClient()
  const remove = useMutation({
    mutationFn: () => deleteSchedule(schedule.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.list })
      onDone(`Agendamento de “${schedule.report.name}” excluído.`)
      onClose()
    },
  })
  return (
    <Dialog
      title="Excluir agendamento?"
      description={`${schedule.report.name} — ${schedule.description}. O relatório continua; só os envios automáticos param.`}
      onClose={remove.isPending ? undefined : onClose}
    >
      {remove.isError && <Alert variant="error">{problemOf(remove.error)}</Alert>}
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose} disabled={remove.isPending}>
          Voltar
        </Button>
        <Button onClick={() => remove.mutate()} disabled={remove.isPending} className="bg-tag-red text-white hover:bg-tag-red/90 dark:text-black">
          {remove.isPending && <Spinner />} Excluir
        </Button>
      </div>
    </Dialog>
  )
}

export function SchedulesPage() {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const canManage = useCan('organization:manage')
  const status = useWorkerStatus()
  const schedules = useSchedules()
  const [notice, setNotice] = useState<string | null>(
    typeof (location.state as { notice?: unknown } | null)?.notice === 'string' ? (location.state as { notice: string }).notice : null,
  )
  const [problem, setProblem] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<Schedule | null>(null)
  // O aviso veio de “Criar/Salvar agendamento”: some ao recarregar a página.
  useEffect(() => {
    if (location.state) navigate(location.pathname, { replace: true, state: null })
  }, [location.pathname, location.state, navigate])

  const toggle = useMutation({
    mutationFn: (schedule: Schedule) => setScheduleActive(schedule.id, !schedule.active),
    onSuccess: (changed) => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.list })
      setProblem(null)
      setNotice(
        changed.active
          ? `Agendamento retomado. Próximo envio: ${changed.next_run_at ? formatRun(changed.next_run_at) : '—'}.`
          : 'Agendamento pausado: nada roda até ele ser retomado.',
      )
    },
    onError: (error) => {
      setNotice(null)
      setProblem(problemOf(error))
    },
  })

  const runNow = useMutation({
    mutationFn: (schedule: Schedule) => runSchedule(schedule.id),
    onSuccess: (schedule) => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.list })
      setProblem(null)
      setNotice(`“${schedule.report.name}” está sendo gerado e enviado agora para ${schedule.recipients.join(', ')}.`)
    },
    onError: (error) => {
      setNotice(null)
      setProblem(problemOf(error))
    },
  })

  const list = schedules.data ?? []
  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title="Agendamentos"
        actions={
          <Button onClick={() => navigate('/agendamentos/novo')}>
            <Plus aria-hidden className="size-4" /> Novo agendamento
          </Button>
        }
      />

      {(status.isError || status.data?.online === false || notice || problem) && (
        <div className="-mt-4 flex flex-col gap-3">
          {status.isError ? (
            <Alert variant="error">{authErrorMessage(status.error)}</Alert>
          ) : (
            status.data && <RobotStatus status={status.data} />
          )}
          {notice && <Alert variant="success">{notice}</Alert>}
          {problem && <Alert variant="error">{problem}</Alert>}
        </div>
      )}

      {schedules.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Carregando…
        </div>
      ) : schedules.isError ? (
        <Alert variant="error">{authErrorMessage(schedules.error)}</Alert>
      ) : list.length === 0 ? (
        <div className="flex flex-col items-center gap-2 border-y border-slate-200 px-6 py-14 text-center">
          <span className="flex size-11 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-ink">
            <CalendarClock aria-hidden className="size-5" />
          </span>
          <p className="mt-2 font-semibold text-slate-950">Nenhum agendamento ainda</p>
          <p className="max-w-md text-sm text-slate-500">
            Escolha um relatório, os dias e o horário: ele roda sozinho, com as respostas que você deixar prontas. Também dá
            para agendar pela tela de um relatório, em “Agendar envio”.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table aria-label="Agendamentos" className={TABLE}>
            <thead>
              <tr>
                <Th icon={FileText}>Relatório</Th>
                <Th icon={Clock} className="hidden md:table-cell">
                  Quando
                </Th>
                <Th icon={Download} className="hidden sm:table-cell">
                  Formato
                </Th>
                <Th icon={Calendar} className="hidden lg:table-cell">
                  Próximo
                </Th>
                <Th className="w-24 text-right">Ligado</Th>
              </tr>
            </thead>
            <tbody>
              {list.map((schedule) => (
                <ScheduleRow
                  key={schedule.id}
                  schedule={schedule}
                  onToggle={() => toggle.mutate(schedule)}
                  onDelete={() => setDeleting(schedule)}
                  onRunNow={() => runNow.mutate(schedule)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {canManage && <EmailDomainsCard />}

      {deleting && <DeleteDialog schedule={deleting} onDone={setNotice} onClose={() => setDeleting(null)} />}
    </div>
  )
}
