import { useQuery } from '@tanstack/react-query'

import { apiRequest } from '@/lib/api'

export interface WorkerStatus {
  /** Algum robô deu sinal de vida há pouco (senão, nada agendado roda). */
  online: boolean
  last_seen_at: string | null
  /** Trabalhos da empresa esperando e rodando agora. */
  queued: number
  running: number
}

export type Frequency = 'daily' | 'weekly' | 'monthly'
export type ExportFormat = 'pdf' | 'excel'

/** Resposta guardada: fixa (`value`, no formato da API) ou data relativa (`relative`). */
export type StoredAnswer = { value: unknown } | { relative: string }

export interface When {
  frequency: Frequency
  /** 0 = segunda … 6 = domingo. */
  weekdays: number[]
  month_day: number | null
  /** HH:MM, horário de Brasília. */
  time_of_day: string
}

export type EmptyBehavior = 'send' | 'skip'

export interface EmailSetup {
  recipients: string[]
  /** Com campos automáticos entre chaves, como {relatorio} e {data}. */
  subject: string
  body: string
  /** Relatório sem nenhum registro: manda mesmo assim (com um aviso) ou não manda. */
  empty_behavior: EmptyBehavior
}

export interface ScheduleInput extends When, EmailSetup {
  report_id: string
  formats: ExportFormat[]
  answers: Record<string, StoredAnswer>
}

export type RunStatus = 'queued' | 'running' | 'sending' | 'sent' | 'skipped' | 'failed' | 'email_failed'

/** Uma execução do agendamento (o histórico). */
export interface Run {
  id: string
  at: string
  manual: boolean
  status: RunStatus
  detail: string | null
  recipients: number
}

export interface Schedule extends When, EmailSetup {
  id: string
  report: { id: string; code: number; name: string; folder: string | null }
  description: string
  formats: ExportFormat[]
  answers: Record<string, StoredAnswer>
  active: boolean
  paused_reason: string | null
  next_run_at: string | null
  last_run: { status: RunStatus; at: string | null; error: string | null } | null
  created_by: { id: string; full_name: string } | null
  can_edit: boolean
}

export interface Preview {
  description: string
  next_runs: string[]
}

export const scheduleKeys = {
  worker: ['jobs', 'status'] as const,
  list: ['schedules'] as const,
  one: (id: string) => ['schedules', id] as const,
  preview: (when: When) => ['schedules', 'preview', when] as const,
  runs: (id: string) => ['schedules', id, 'runs'] as const,
  fields: ['schedules', 'fields'] as const,
  emailDomains: ['organization', 'email-domains'] as const,
}

export function useWorkerStatus() {
  return useQuery({
    queryKey: scheduleKeys.worker,
    queryFn: () => apiRequest<WorkerStatus>('/jobs/status'),
    refetchInterval: 15_000,
  })
}

export function useSchedules() {
  return useQuery({ queryKey: scheduleKeys.list, queryFn: () => apiRequest<Schedule[]>('/schedules'), refetchInterval: 30_000 })
}

export function useSchedule(id: string | undefined) {
  return useQuery({
    queryKey: scheduleKeys.one(id ?? ''),
    queryFn: () => apiRequest<Schedule>(`/schedules/${id}`),
    enabled: Boolean(id),
  })
}

export function usePreview(when: When, enabled: boolean) {
  return useQuery({
    queryKey: scheduleKeys.preview(when),
    queryFn: () => apiRequest<Preview>('/schedules/preview', { method: 'POST', body: when }),
    enabled,
    staleTime: 60_000,
  })
}

export function useRuns(id: string | undefined) {
  return useQuery({
    queryKey: scheduleKeys.runs(id ?? ''),
    queryFn: () => apiRequest<Run[]>(`/schedules/${id}/runs`),
    enabled: Boolean(id),
    // Enquanto algo roda ou está sendo enviado, a lista se atualiza sozinha.
    refetchInterval: (query) =>
      query.state.data?.some((run) => ['queued', 'running', 'sending'].includes(run.status)) ? 3000 : false,
  })
}

/** Os campos automáticos do e-mail ({relatorio}, {data}…) com o que cada um vira. */
export function useEmailFields() {
  return useQuery({
    queryKey: scheduleKeys.fields,
    queryFn: () => apiRequest<Record<string, string>>('/schedules/fields'),
    staleTime: Infinity,
  })
}

/** Domínios para onde os relatórios agendados podem ir; vazio = qualquer e-mail. */
export function useEmailDomains() {
  return useQuery({
    queryKey: scheduleKeys.emailDomains,
    queryFn: () => apiRequest<{ domains: string[] }>('/organization/email-domains'),
  })
}

export const saveEmailDomains = (domains: string[]) =>
  apiRequest<{ domains: string[] }>('/organization/email-domains', { method: 'PUT', body: { domains } })

export const runSchedule = (id: string) => apiRequest<Schedule>(`/schedules/${id}/run`, { method: 'POST' })

export const saveSchedule = (input: ScheduleInput, id?: string) =>
  apiRequest<Schedule>(id ? `/schedules/${id}` : '/schedules', { method: id ? 'PUT' : 'POST', body: input })

export const setScheduleActive = (id: string, active: boolean) =>
  apiRequest<Schedule>(`/schedules/${id}/${active ? 'resume' : 'pause'}`, { method: 'POST' })

export const deleteSchedule = (id: string) => apiRequest<void>(`/schedules/${id}`, { method: 'DELETE' })

const runFormat = new Intl.DateTimeFormat('pt-BR', {
  weekday: 'short',
  day: '2-digit',
  month: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: 'America/Sao_Paulo',
})

/** "qui., 08/10 às 08:00" (horário de Brasília). */
export function formatRun(iso: string): string {
  const parts = Object.fromEntries(runFormat.formatToParts(new Date(iso)).map((p) => [p.type, p.value]))
  return `${parts.weekday}, ${parts.day}/${parts.month} às ${parts.hour}:${parts.minute}`
}

export const DEFAULT_SUBJECT = '{relatorio} — {data}'
export const DEFAULT_BODY =
  'Olá,\n\nSegue em anexo o relatório “{relatorio}”, gerado em {data} às {hora}.\n\nAtenciosamente,\n{remetente}'

/** O que aconteceu numa execução, em poucas palavras. */
export function runText(status: RunStatus, recipients = 0): string {
  switch (status) {
    case 'queued':
      return 'Na fila'
    case 'running':
      return 'Gerando o relatório'
    case 'sending':
      return 'Enviando o e-mail'
    case 'sent':
      return recipients ? `Enviado para ${recipients === 1 ? '1 pessoa' : `${recipients} pessoas`}` : 'Enviado'
    case 'skipped':
      return 'Sem registros: não enviado'
    case 'failed':
      return 'Falhou'
    case 'email_failed':
      return 'E-mail não entregue'
  }
}
