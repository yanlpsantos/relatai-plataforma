import { Play, Search } from 'lucide-react'
import { useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'

import { countValues, formatHint, formatPlaceholder, joinValues, splitValues, type Draft } from './answers'
import { DateInput } from './DateInput'
import { useLookup } from './lookup'
import { LookupDialog } from './LookupDialog'
import type { Lookup, Question } from './types'

interface ControlProps {
  id?: string
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}

/**
 * A lupa de uma pergunta com lista de opções: pesquisa a própria lista (sem ir ao banco), pelo
 * valor ou pelo nome, 50 por vez.
 */
function optionsLookup(question: Question): Lookup {
  const plain = (text: string) =>
    text
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
  const options = question.options ?? []
  const named = options.some((o) => o.label !== String(o.value))
  return async (_key, search, offset) => {
    const needle = plain(search.trim())
    const found = options.filter((o) => !needle || plain(String(o.value)).includes(needle) || plain(o.label).includes(needle))
    return {
      value_title: named ? 'Valor' : question.label,
      label_title: named ? 'Nome' : null,
      items: found.slice(offset, offset + 50).map((o) => ({ value: o.value, label: o.label !== String(o.value) ? o.label : null })),
      has_more: found.length > offset + 50,
    }
  }
}

/** A pesquisa no banco, com o nome dado a cada opção quando o cadastro não tem um. */
function withOptionNames(lookup: Lookup, question: Question): Lookup {
  const names = new Map((question.options ?? []).filter((o) => o.label !== String(o.value)).map((o) => [String(o.value), o.label]))
  return async (key, search, offset) => {
    const page = await lookup(key, search, offset)
    if (names.size === 0) return page
    return {
      ...page,
      label_title: page.label_title ?? 'Nome',
      items: page.items.map((item) => ({ ...item, label: item.label ?? names.get(String(item.value)) ?? null })),
    }
  }
}

/** Campo com a lupa no canto direito: abre a escolha de registros do banco. */
function WithLookup({
  question,
  text,
  onChange,
  children,
}: {
  question: Question
  text: string
  onChange: (value: Draft) => void
  children: ReactNode
}) {
  const database = useLookup()
  const [open, setOpen] = useState(false)
  // No banco, com os dados do cadastro ao lado (o nome); com lista de opções, o banco mostra só
  // as opções. Sem pesquisa no banco, a lupa mostra a própria lista.
  const lookup =
    question.lookup && database
      ? question.options
        ? withOptionNames(database, question)
        : database
      : question.options
        ? optionsLookup(question)
        : null
  if (!lookup) return children
  const current = question.multiple ? splitValues(question.type, text) : text.trim() ? [text.trim()] : []
  return (
    <div className="relative">
      {children}
      <button
        type="button"
        aria-label={`Pesquisar ${question.label}`}
        title="Pesquisar"
        onClick={() => setOpen(true)}
        className="absolute top-1 right-1 flex size-7 items-center justify-center rounded-md text-slate-500 outline-none hover:bg-ink/[0.05] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <Search aria-hidden className="size-4" />
      </button>
      {open && (
        <LookupDialog
          question={question}
          lookup={lookup}
          selected={current}
          onClose={() => setOpen(false)}
          onConfirm={(values) => {
            setOpen(false)
            onChange(question.multiple ? joinValues(question.type, values) : (values[0] ?? ''))
          }}
        />
      )}
    </div>
  )
}

export function QuestionControl({
  question,
  value,
  onChange,
  ...control
}: ControlProps & { question: Question; value: Draft; onChange: (value: Draft) => void }) {
  const text = Array.isArray(value) ? '' : value
  // A lupa ocupa o canto direito do campo: o texto não passa por baixo dela.
  const database = useLookup()
  const lookable = Boolean(question.options) || Boolean(database && question.lookup)
  const blankOption = !question.required && <option value="">(sem resposta)</option>

  if (question.options && !question.multiple) {
    return (
      <Select {...control} value={text} onChange={(e) => onChange(e.target.value)}>
        {question.required && text === '' && (
          <option value="" disabled>
            Escolha…
          </option>
        )}
        {blankOption}
        {question.options.map((option) => (
          <option key={String(option.value)} value={String(option.value)}>
            {option.label}
          </option>
        ))}
      </Select>
    )
  }
  if (question.type === 'boolean') {
    return (
      <Select {...control} value={text} onChange={(e) => onChange(e.target.value)}>
        {question.required && text === '' && (
          <option value="" disabled>
            Escolha…
          </option>
        )}
        {blankOption}
        <option value="true">Sim</option>
        <option value="false">Não</option>
      </Select>
    )
  }
  if (question.multiple) {
    // Uma linha enquanto cabe; com muitos valores, cresce até 4 linhas e rola por dentro.
    const count = countValues(question.type, text)
    return (
      <div>
        <WithLookup question={question} text={text} onChange={onChange}>
          <textarea
            {...control}
            value={text}
            onChange={(e) => onChange(e.target.value)}
            rows={Math.min(4, Math.max(1, Math.ceil(text.length / 48)))}
            spellCheck={false}
            className={cn(
              'block min-h-9 w-full resize-none rounded-lg border border-slate-200 bg-surface px-3 py-[0.4375rem] text-sm leading-5 text-slate-900 hover:border-slate-300',
              'focus-visible:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-100 aria-invalid:border-red-500',
              lookable && 'pr-10',
            )}
          />
        </WithLookup>
        {count > 1 && <p className="mt-1 text-xs text-slate-500">{count} valores</p>}
      </div>
    )
  }
  if (question.type === 'date') {
    return <DateInput {...control} value={text} onChange={onChange} label={question.label} />
  }
  const numeric = question.type === 'integer' || question.type === 'decimal'
  return (
    <WithLookup question={question} text={text} onChange={onChange}>
      <Input
        {...control}
        value={text}
        onChange={(e) => onChange(e.target.value)}
        inputMode={numeric ? 'decimal' : undefined}
        placeholder={formatPlaceholder(question)}
        autoComplete="off"
        className={lookable ? 'pr-10' : undefined}
      />
    </WithLookup>
  )
}

/** Os campos das perguntas, na ordem da tela (sem as lupas e o calendário escondido). */
const FIELDS = 'input:not([type=date]):not([tabindex="-1"]), select, textarea'

export function QuestionsForm({
  questions,
  drafts,
  errors,
  running,
  onChange,
  onRun,
}: {
  questions: Question[]
  drafts: Record<string, Draft>
  errors: Record<string, string>
  running: boolean
  onChange: (key: string, value: Draft) => void
  onRun: () => void
}) {
  const run = useRef<HTMLButtonElement>(null)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    onRun()
  }
  // Enter num campo desce para o próximo; no último, vai para “Rodar relatório” (e lá, Enter
  // roda). Shift+Enter num campo de vários valores continua quebrando a linha.
  const next = (event: KeyboardEvent<HTMLFormElement>) => {
    const target = event.target as HTMLElement
    if (event.key !== 'Enter' || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return
    if (event.nativeEvent.isComposing || !event.currentTarget.contains(target)) return // a lupa abre num portal
    const fields = [...event.currentTarget.querySelectorAll<HTMLElement>(FIELDS)]
    const at = fields.indexOf(target)
    if (at < 0) return
    event.preventDefault()
    const following = fields[at + 1]
    if (following) following.focus()
    else run.current?.focus()
  }
  return (
    <form
      onSubmit={submit}
      onKeyDown={next}
      aria-label={questions.length > 0 ? 'Perguntas do relatório' : undefined}
      noValidate
      className="flex flex-col gap-4"
    >
      {questions.length > 0 && (
        <>
          {/* Uma pergunta embaixo da outra; com muitas (mais de ~6), a área rola por dentro e o
              “Rodar relatório” continua à vista logo abaixo. */}
          <div
            className="-mx-1 flex max-h-[min(28rem,55svh)] max-w-md flex-col gap-4 overflow-y-auto overscroll-contain px-1 py-0.5"
          >
            {questions.map((question) => (
              <FormField
                key={question.key}
                label={question.required ? question.label : `${question.label} (opcional)`}
                hint={formatHint(question)}
                error={errors[question.key]}
              >
                <QuestionControl
                  question={question}
                  value={drafts[question.key] ?? ''}
                  onChange={(value) => onChange(question.key, value)}
                />
              </FormField>
            ))}
          </div>
        </>
      )}
      <div>
        <Button ref={run} type="submit" disabled={running}>
          {running ? <Spinner /> : <Play aria-hidden className="size-4" />}
          {running ? 'Gerando…' : 'Rodar relatório'}
        </Button>
      </div>
    </form>
  )
}
