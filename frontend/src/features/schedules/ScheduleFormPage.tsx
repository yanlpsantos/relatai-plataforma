import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CalendarClock, Send } from 'lucide-react'
import { useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { FormSection, PageHeader } from '@/components/ui/page'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { useAuth } from '@/features/auth/auth-context'
import { authErrorMessage } from '@/features/auth/errors'
import { convertDraft, initialDraft, type Draft } from '@/features/reports/answers'
import { categoryPath } from '@/features/reports/categories'
import { formatCode } from '@/features/reports/code'
import { useQuestions, useReports } from '@/features/reports/hooks'
import { lookupSaved } from '@/features/reports/api'
import { LookupContext } from '@/features/reports/lookup'
import { QuestionControl } from '@/features/reports/QuestionsForm'
import type { Question, ReportSummary } from '@/features/reports/types'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

import {
  DEFAULT_BODY,
  DEFAULT_SUBJECT,
  formatRun,
  runSchedule,
  runText,
  saveSchedule,
  scheduleKeys,
  useEmailFields,
  usePreview,
  useRuns,
  useSchedule,
  type EmailSetup,
  type ExportFormat,
  type RunStatus,
  type Frequency,
  type Schedule,
  type StoredAnswer,
  type When,
} from './api'

const WEEKDAYS = [
  ['Seg', 'segunda'],
  ['Ter', 'terça'],
  ['Qua', 'quarta'],
  ['Qui', 'quinta'],
  ['Sex', 'sexta'],
  ['Sáb', 'sábado'],
  ['Dom', 'domingo'],
] as const

const FREQUENCIES: { value: Frequency; label: string }[] = [
  { value: 'daily', label: 'Todo dia' },
  { value: 'weekly', label: 'Dias da semana' },
  { value: 'monthly', label: 'Uma vez por mês' },
]

/** Datas que acompanham o calendário, calculadas no dia de cada envio. */
const RELATIVE: [string, string][] = [
  ['today', 'Dia do envio'],
  ['month_start', 'Início do mês do envio'],
  ['month_end', 'Fim do mês do envio'],
  ['previous_month_start', 'Início do mês anterior'],
  ['previous_month_end', 'Fim do mês anterior'],
  ['year_start', 'Início do ano'],
  ['year_end', 'Fim do ano'],
  ['previous_year_start', 'Início do ano passado'],
  ['previous_year_end', 'Fim do ano passado'],
]
const RELATIVE_LABEL = Object.fromEntries(RELATIVE)

/** Como a pergunta é respondida no agendamento. */
type AnswerDraft = { mode: 'default' } | { mode: 'relative'; relative: string } | { mode: 'fixed'; draft: Draft }

const isDate = (question: Question) => (question.type === 'date' || question.type === 'datetime') && !question.multiple

function hasDefault(question: Question): boolean {
  return Boolean(question.relative_default) || (question.default !== null && question.default !== undefined)
}

function startDraft(question: Question, stored: StoredAnswer | undefined): AnswerDraft {
  if (stored && 'relative' in stored) return { mode: 'relative', relative: stored.relative }
  if (stored && 'value' in stored) {
    return { mode: 'fixed', draft: initialDraft({ ...question, default: stored.value as Question['default'] }) }
  }
  if (hasDefault(question) || !question.required) return { mode: 'default' }
  return isDate(question) ? { mode: 'relative', relative: 'today' } : { mode: 'fixed', draft: initialDraft(question) }
}

function defaultText(question: Question): string {
  if (question.relative_default) return `padrão do relatório: ${RELATIVE_LABEL[question.relative_default]?.toLowerCase() ?? ''}`
  const draft = initialDraft(question)
  const shown = Array.isArray(draft) ? draft.join(', ') : draft
  return shown ? `padrão do relatório: ${shown}` : 'sem resposta'
}

function Section({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <FormSection title={title} description={hint}>
      {children}
    </FormSection>
  )
}

function ReportPicker({
  reports,
  value,
  onChange,
}: {
  reports: ReportSummary[]
  value: string
  onChange: (id: string) => void
}) {
  const groups = useMemo(() => {
    const byFolder = new Map<string, ReportSummary[]>()
    for (const report of [...reports].sort((a, b) => a.code - b.code)) {
      const folder = report.category ? categoryPath(report.category) : 'Sem pasta'
      byFolder.set(folder, [...(byFolder.get(folder) ?? []), report])
    }
    return [...byFolder.entries()].sort(([a], [b]) => a.localeCompare(b, 'pt-BR'))
  }, [reports])
  return (
    <FormField label="Relatório">
      <Select value={value} onChange={(e) => onChange(e.target.value)} required>
        <option value="" disabled>
          Escolha o relatório…
        </option>
        {groups.map(([folder, items]) => (
          <optgroup key={folder} label={folder}>
            {items.map((report) => (
              <option key={report.id} value={report.id}>
                {formatCode(report.code)} {report.name}
              </option>
            ))}
          </optgroup>
        ))}
      </Select>
    </FormField>
  )
}

function WhenFields({ when, onChange }: { when: When; onChange: (when: When) => void }) {
  const ready = when.frequency !== 'weekly' || when.weekdays.length > 0
  const preview = usePreview(when, ready && /^\d{2}:\d{2}$/.test(when.time_of_day))
  const toggleDay = (day: number) =>
    onChange({
      ...when,
      weekdays: when.weekdays.includes(day) ? when.weekdays.filter((d) => d !== day) : [...when.weekdays, day].sort(),
    })
  return (
    <div className="flex flex-col gap-4">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-medium text-slate-950">Repetir</legend>
        <div className="inline-flex w-fit flex-wrap gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-0.5">
          {FREQUENCIES.map((option) => (
            <label
              key={option.value}
              className={cn(
                'flex h-[1.875rem] cursor-pointer items-center rounded-lg px-3 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-500',
                when.frequency === option.value ? 'bg-surface font-medium text-slate-950 ring-1 ring-slate-200' : 'text-slate-500 hover:text-ink',
              )}
            >
              <input
                type="radio"
                name="frequency"
                value={option.value}
                checked={when.frequency === option.value}
                onChange={() =>
                  onChange({
                    ...when,
                    frequency: option.value,
                    weekdays: option.value === 'weekly' && when.weekdays.length === 0 ? [0, 1, 2, 3, 4] : when.weekdays,
                    month_day: option.value === 'monthly' ? (when.month_day ?? 1) : when.month_day,
                  })
                }
                className="sr-only"
              />
              {option.label}
            </label>
          ))}
        </div>
      </fieldset>

      {when.frequency === 'weekly' && (
        <fieldset>
          <legend className="mb-2 text-sm font-medium text-slate-950">Dias</legend>
          <div className="flex flex-wrap gap-1">
            {WEEKDAYS.map(([short, full], day) => (
              <button
                key={short}
                type="button"
                aria-pressed={when.weekdays.includes(day)}
                aria-label={full}
                onClick={() => toggleDay(day)}
                className={cn(
                  'h-8 w-11 rounded-lg border text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
                  when.weekdays.includes(day) ? 'border-primary bg-primary text-on-primary' : 'border-slate-200 bg-surface text-ink hover:bg-slate-50',
                )}
              >
                {short}
              </button>
            ))}
          </div>
          {when.weekdays.length === 0 && <p className="mt-1 text-xs text-tag-red">Escolha pelo menos um dia.</p>}
        </fieldset>
      )}

      <div className="flex flex-wrap gap-4">
        {when.frequency === 'monthly' && (
          <div className="w-48">
            <FormField label="Dia do mês" hint="Nos meses mais curtos, no último dia.">
              <Select value={String(when.month_day ?? 1)} onChange={(e) => onChange({ ...when, month_day: Number(e.target.value) })}>
                {Array.from({ length: 31 }, (_, i) => i + 1).map((day) => (
                  <option key={day} value={day}>
                    Dia {day}
                  </option>
                ))}
              </Select>
            </FormField>
          </div>
        )}
        <div className="w-40">
          <FormField label="Horário" hint="Horário de Brasília.">
            <Input type="time" value={when.time_of_day} onChange={(e) => onChange({ ...when, time_of_day: e.target.value })} required />
          </FormField>
        </div>
      </div>

      {preview.data && ready && (
        <div className="flex items-start gap-2 rounded-xl bg-tag-blue-bg px-3 py-2.5 text-sm text-tag-blue" role="status">
          <CalendarClock aria-hidden className="mt-0.5 size-4 shrink-0" />
          <span>
            <strong className="font-medium">{preview.data.description}.</strong> Próximos:{' '}
            {preview.data.next_runs.map(formatRun).join(' · ')}
          </span>
        </div>
      )}
    </div>
  )
}

function AnswerField({
  question,
  value,
  error,
  onChange,
}: {
  question: Question
  value: AnswerDraft
  error?: string
  onChange: (value: AnswerDraft) => void
}) {
  const label = question.required ? question.label : `${question.label} (opcional)`
  const modes: { value: string; label: string }[] = [
    ...(hasDefault(question) || !question.required ? [{ value: 'default', label: `Como no relatório (${defaultText(question)})` }] : []),
    ...(isDate(question) ? RELATIVE.map(([kind, text]) => ({ value: `relative:${kind}`, label: text })) : []),
    { value: 'fixed', label: isDate(question) ? 'Uma data fixa' : 'Resposta fixa' },
  ]
  const current = value.mode === 'relative' ? `relative:${value.relative}` : value.mode
  const choose = (choice: string) => {
    if (choice === 'default') onChange({ mode: 'default' })
    else if (choice.startsWith('relative:')) onChange({ mode: 'relative', relative: choice.slice('relative:'.length) })
    else onChange({ mode: 'fixed', draft: initialDraft(question) })
  }
  return (
    <div className="flex flex-col gap-2">
      <FormField label={label} error={value.mode === 'fixed' ? undefined : error}>
        <Select value={current} onChange={(e) => choose(e.target.value)}>
          {modes.map((mode) => (
            <option key={mode.value} value={mode.value}>
              {mode.label}
            </option>
          ))}
        </Select>
      </FormField>
      {value.mode === 'fixed' && (
        <div className="pl-4">
          <FormField label={`${question.label}: resposta`} error={error}>
            <QuestionControl question={question} value={value.draft} onChange={(draft) => onChange({ mode: 'fixed', draft })} />
          </FormField>
        </div>
      )}
    </div>
  )
}

/** Para quem, assunto e texto — com os campos automáticos ({relatorio}, {data}…) a um clique. */
function EmailFields({
  value,
  recipients,
  errors,
  onChange,
  onRecipients,
}: {
  value: EmailSetup
  recipients: string
  errors: Record<string, string>
  onChange: (value: EmailSetup) => void
  onRecipients: (text: string) => void
}) {
  const fields = useEmailFields()
  const subject = useRef<HTMLInputElement>(null)
  const body = useRef<HTMLTextAreaElement>(null)
  const last = useRef<'subject' | 'body'>('body')
  const insert = (name: string) => {
    const target = last.current === 'subject' ? subject.current : body.current
    const key = last.current
    const text = value[key]
    const start = target?.selectionStart ?? text.length
    const end = target?.selectionEnd ?? text.length
    const token = `{${name}}`
    onChange({ ...value, [key]: text.slice(0, start) + token + text.slice(end) })
    requestAnimationFrame(() => {
      target?.focus()
      target?.setSelectionRange(start + token.length, start + token.length)
    })
  }
  const count = splitRecipients(recipients).length
  return (
    <div className="flex flex-col gap-4">
      <FormField
        label="Para"
        hint={`Um e-mail por linha (ou separados por vírgula), até 20.${count ? ` ${count === 1 ? '1 destinatário' : `${count} destinatários`}.` : ''}`}
        error={errors.recipients}
      >
        <textarea
          value={recipients}
          onChange={(e) => onRecipients(e.target.value)}
          rows={3}
          autoComplete="off"
          className={TEXTAREA}
        />
      </FormField>
      <FormField label="Assunto" error={errors.subject}>
        <Input
          ref={subject}
          value={value.subject}
          maxLength={200}
          onFocus={() => (last.current = 'subject')}
          onChange={(e) => onChange({ ...value, subject: e.target.value })}
        />
      </FormField>
      <FormField label="Texto" error={errors.body}>
        <textarea
          ref={body}
          value={value.body}
          maxLength={4000}
          rows={7}
          onFocus={() => (last.current = 'body')}
          onChange={(e) => onChange({ ...value, body: e.target.value })}
          className={TEXTAREA}
        />
      </FormField>
      {fields.data && (
        <div className="flex flex-col gap-1.5">
          <p className="text-[0.8125rem] text-slate-500">Campos automáticos (clique para pôr no assunto ou no texto; viram o valor do dia do envio):</p>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(fields.data).map(([name, meaning]) => (
              <button
                key={name}
                type="button"
                title={meaning}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => insert(name)}
                className="rounded border border-slate-200 bg-slate-50 px-1.5 py-1 font-mono text-xs text-ink hover:bg-tag-blue-bg hover:text-tag-blue"
              >
                {`{${name}}`}
              </button>
            ))}
          </div>
        </div>
      )}
      <fieldset>
        <legend className="mb-2 text-sm font-medium text-slate-950">Se o relatório vier sem nenhum registro</legend>
        <div className="flex flex-col gap-2 text-sm text-ink">
          {(
            [
              ['send', 'Mandar mesmo assim, com um aviso no e-mail'],
              ['skip', 'Não mandar nada'],
            ] as const
          ).map(([option, text]) => (
            <label key={option} className="flex cursor-pointer items-center gap-2">
              <input
                type="radio"
                name="empty_behavior"
                checked={value.empty_behavior === option}
                onChange={() => onChange({ ...value, empty_behavior: option })}
                className="size-4 accent-slate-950"
              />
              {text}
            </label>
          ))}
        </div>
      </fieldset>
    </div>
  )
}

const RUN_STYLE: Record<RunStatus, string> = {
  queued: 'bg-tag-gray-bg text-tag-gray',
  running: 'bg-tag-blue-bg text-tag-blue',
  sending: 'bg-tag-blue-bg text-tag-blue',
  sent: 'bg-tag-green-bg text-tag-green',
  skipped: 'bg-tag-gray-bg text-tag-gray',
  failed: 'bg-tag-red-bg text-tag-red',
  email_failed: 'bg-tag-red-bg text-tag-red',
}

/** As últimas execuções, com o botão “Enviar agora”. */
function History({ schedule }: { schedule: Schedule }) {
  const queryClient = useQueryClient()
  const runs = useRuns(schedule.id)
  const now = useMutation({
    mutationFn: () => runSchedule(schedule.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.runs(schedule.id) })
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.list })
    },
  })
  return (
    <Section title="Histórico de envios" hint="As últimas 20 vezes que o agendamento rodou.">
      {schedule.can_edit && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" onClick={() => now.mutate()} disabled={now.isPending}>
            {now.isPending ? <Spinner /> : <Send aria-hidden className="size-4" />} Enviar agora
          </Button>
          <span className="text-xs text-slate-500">Roda e envia já, com o que está salvo; os próximos horários continuam.</span>
        </div>
      )}
      {now.isError && <Alert variant="error">{authErrorMessage(now.error)}</Alert>}
      {runs.data && runs.data.length === 0 && <p className="text-sm text-slate-600">Ainda não rodou nenhuma vez.</p>}
      {runs.data && runs.data.length > 0 && (
        <ul aria-label="Histórico de envios" className="divide-y divide-slate-200 border-y border-slate-200">
          {runs.data.map((run) => (
            <li key={run.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
              <span className="w-40 shrink-0 text-slate-500">{formatRun(run.at)}</span>
              <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium', RUN_STYLE[run.status])}>
                {runText(run.status, run.recipients)}
              </span>
              {run.manual && <span className="text-xs text-slate-500">enviado na hora</span>}
              {run.detail && <span className="basis-full text-xs text-slate-600">{run.detail}</span>}
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

const TEXTAREA = cn(
  'w-full rounded-lg border border-slate-200 bg-surface px-2.5 py-2 text-sm text-slate-900 hover:border-slate-300',
  'focus-visible:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-100 aria-invalid:border-red-500',
)

const splitRecipients = (text: string) =>
  text
    .split(/[\s,;]+/)
    .map((item) => item.trim())
    .filter(Boolean)

function ScheduleForm({ schedule, initialReport }: { schedule: Schedule | null; initialReport: string }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const reports = useReports()
  const [reportId, setReportId] = useState(schedule?.report.id ?? initialReport)
  const questions = useQuestions(reportId)
  const [when, setWhen] = useState<When>({
    frequency: schedule?.frequency ?? 'weekly',
    weekdays: schedule?.weekdays ?? [0, 1, 2, 3, 4],
    month_day: schedule?.month_day ?? null,
    time_of_day: schedule?.time_of_day ?? '08:00',
  })
  const [formats, setFormats] = useState<ExportFormat[]>(schedule?.formats ?? ['pdf'])
  const auth = useAuth()
  const me = auth.status === 'authenticated' ? auth.user.email : ''
  const [email, setEmail] = useState<EmailSetup>({
    recipients: [],
    subject: schedule?.subject ?? DEFAULT_SUBJECT,
    body: schedule?.body ?? DEFAULT_BODY,
    empty_behavior: schedule?.empty_behavior ?? 'send',
  })
  const [recipients, setRecipients] = useState((schedule?.recipients ?? (me ? [me] : [])).join('\n'))
  const [emailErrors, setEmailErrors] = useState<Record<string, string>>({})
  // Respostas por relatório (trocar de relatório recomeça as respostas).
  const [answers, setAnswers] = useState<Record<string, Record<string, AnswerDraft>>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const editable = schedule?.can_edit ?? true

  const list = questions.data ?? []
  const stored = schedule && schedule.report.id === reportId ? schedule.answers : {}
  const drafts: Record<string, AnswerDraft> = Object.fromEntries(
    list.map((q) => [q.key, answers[reportId]?.[q.key] ?? startDraft(q, stored[q.key])]),
  )

  const save = useMutation({
    mutationFn: (input: Parameters<typeof saveSchedule>[0]) => saveSchedule(input, schedule?.id),
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.list })
      const next = saved.next_run_at ? ` Próximo: ${formatRun(saved.next_run_at)}.` : ''
      navigate('/agendamentos', {
        state: { notice: `${schedule ? 'Agendamento salvo' : 'Agendamento criado'}: ${saved.report.name}, ${saved.description.toLowerCase()}.${next}` },
      })
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'invalid_email_setup' && Array.isArray(error.details)) {
        setEmailErrors(Object.fromEntries((error.details as { path: string; message: string }[]).map((d) => [d.path, d.message])))
      }
      if (error instanceof ApiError && error.code === 'invalid_answers' && Array.isArray(error.details)) {
        setErrors(Object.fromEntries((error.details as { path: string; message: string }[]).map((d) => [d.path, d.message])))
      }
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const found: Record<string, string> = {}
    const stored: Record<string, StoredAnswer> = {}
    for (const question of list) {
      const draft = drafts[question.key]!
      if (draft.mode === 'relative') stored[question.key] = { relative: draft.relative }
      if (draft.mode !== 'fixed') continue
      const converted = convertDraft(question, draft.draft)
      if (converted === undefined) continue
      if ('error' in converted) found[question.key] = converted.error
      else stored[question.key] = { value: converted.value }
    }
    setErrors(found)
    if (Object.keys(found).length > 0 || !reportId || formats.length === 0) return
    setEmailErrors({})
    save.mutate({ report_id: reportId, ...when, formats, answers: stored, ...email, recipients: splitRecipients(recipients) })
  }

  const toggleFormat = (format: ExportFormat) =>
    setFormats((current) => (current.includes(format) ? current.filter((f) => f !== format) : [...current, format]))
  const generalError =
    save.isError && !(save.error instanceof ApiError && ['invalid_answers', 'invalid_email_setup'].includes(save.error.code))

  return (
    <form onSubmit={submit} noValidate className="flex flex-col">
      {!editable && (
        <Alert className="mb-6">Só quem criou o agendamento ({schedule?.created_by?.full_name}) ou um administrador pode mudá-lo.</Alert>
      )}
      <fieldset disabled={!editable || save.isPending} className="flex flex-col border-b border-slate-200">
        <Section title="Qual relatório">
          {reports.isPending ? (
            <Spinner />
          ) : (
            <ReportPicker reports={reports.data ?? []} value={reportId} onChange={(id) => setReportId(id)} />
          )}
        </Section>

        <Section title="Quando">
          <WhenFields when={when} onChange={setWhen} />
        </Section>

        {reportId && list.length > 0 && (
          <Section
            title="Perguntas do relatório"
            hint="Ninguém vai estar lá para responder: deixe as respostas prontas. As datas relativas são calculadas no dia de cada envio."
          >
            <LookupContext value={(key, search, offset) => lookupSaved(reportId, key, search, offset)}>
              <div className="flex max-w-md flex-col gap-4">
                {list.map((question) => (
                  <AnswerField
                    key={question.key}
                    question={question}
                    value={drafts[question.key]!}
                    error={errors[question.key]}
                    onChange={(value) =>
                      setAnswers((all) => ({ ...all, [reportId]: { ...drafts, ...all[reportId], [question.key]: value } }))
                    }
                  />
                ))}
              </div>
            </LookupContext>
          </Section>
        )}

        <Section title="Formato" hint="Os arquivos que o robô gera a cada envio.">
          <div className="flex flex-wrap gap-4">
            {(['pdf', 'excel'] as const).map((format) => (
              <label key={format} className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                <input type="checkbox" checked={formats.includes(format)} onChange={() => toggleFormat(format)} className="size-4 accent-slate-950" />
                {format === 'pdf' ? 'PDF' : 'Excel'}
              </label>
            ))}
          </div>
          {formats.length === 0 && <p className="text-xs text-tag-red">Escolha pelo menos um formato.</p>}
        </Section>

        <Section title="E-mail" hint="Os arquivos vão anexados, num e-mail só para todos os destinatários.">
          <EmailFields value={email} recipients={recipients} errors={emailErrors} onChange={setEmail} onRecipients={setRecipients} />
        </Section>
      </fieldset>
      {generalError && <Alert className="mt-4" variant="error">{save.error instanceof ApiError && save.error.status < 500 ? save.error.message : authErrorMessage(save.error)}</Alert>}
      {(Object.keys(errors).length > 0 || Object.keys(emailErrors).length > 0) && (
        <Alert variant="error" className="mt-4">
          Confira o que está marcado acima.
        </Alert>
      )}
      <div className="flex justify-end gap-2 pt-6">
        <Button variant="secondary" onClick={() => navigate('/agendamentos')} disabled={save.isPending}>
          Cancelar
        </Button>
        {editable && (
          <Button type="submit" disabled={save.isPending || !reportId || formats.length === 0 || (when.frequency === 'weekly' && when.weekdays.length === 0)}>
            {save.isPending && <Spinner />} {schedule ? 'Salvar agendamento' : 'Criar agendamento'}
          </Button>
        )}
      </div>
    </form>
  )
}

/** Novo agendamento (`/agendamentos/novo`, opcionalmente `?relatorio=<id>`) ou um existente. */
export function ScheduleFormPage() {
  const { id } = useParams()
  const [search] = useSearchParams()
  const existing = useSchedule(id)
  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title={id ? 'Editar agendamento' : 'Novo agendamento'}
        subtitle={id ? undefined : 'Escolha um relatório, os dias e o horário. Ele roda sozinho, com as respostas que você deixar prontas.'}
      />
      {id && existing.isPending ? (
        <Spinner />
      ) : id && existing.isError ? (
        <Alert variant="error">{authErrorMessage(existing.error)}</Alert>
      ) : (
        <>
          <ScheduleForm schedule={existing.data ?? null} initialReport={search.get('relatorio') ?? ''} />
          {existing.data && <History schedule={existing.data} />}
        </>
      )}
    </div>
  )
}
