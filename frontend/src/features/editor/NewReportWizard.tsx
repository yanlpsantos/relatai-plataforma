import { useQuery } from '@tanstack/react-query'
import { FileText, Folder, Sheet } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { normalize } from '@/features/catalog/labels'
import { useDataSources } from '@/features/datasources/hooks'
import { readySources } from '@/features/datasources/ready'
import type { DataSource } from '@/features/datasources/types'
import { nextReportCode } from '@/features/reports/api'
import { findCategory } from '@/features/reports/categories'
import { formatCode, parseCode } from '@/features/reports/code'
import { useCategories, useReports } from '@/features/reports/hooks'
import type { ReportCategory } from '@/features/reports/types'
import { cn } from '@/lib/utils'

import type { Output } from './definition'

export interface WizardResult {
  code: number
  name: string
  categoryId: string | null
  source: DataSource
  output: Output
}

const OUTPUTS: { value: Output; label: string; hint: string; icon: typeof FileText }[] = [
  { value: 'a4', label: 'Folha A4', hint: 'Para ver na tela, imprimir e gerar PDF.', icon: FileText },
  { value: 'excel', label: 'Planilha do Excel', hint: 'Muitas colunas, para baixar e trabalhar no Excel.', icon: Sheet },
]

/** Mesmo critério da API para nomes repetidos: sem diferenciar maiúsculas nem acentos. */
const nameKey = (name: string) => normalize(name.trim().replace(/\s+/g, ' '))

/**
 * Novo relatório, numa tela só: código, nome e — só com mais de um banco — o banco. A categoria é a
 * de onde se clicou em “Novo relatório”; a tabela base é escolhida no editor (em “Relatório”).
 */
export function NewReportWizard({ onDone }: { onDone: (result: WizardResult) => void }) {
  const sources = useDataSources()
  const reports = useReports()
  const categories = useCategories()
  // A pasta de onde se clicou em “Novo relatório” (todo relatório novo nasce numa pasta).
  const [params] = useSearchParams()
  const found = findCategory(categories.data, params.get('categoria'))
  const category = found?.category ?? null
  const where = found ? (found.parent ? `${found.parent.name} › ${found.category.name}` : found.category.name) : ''
  // Sugestão: o próximo código livre da pasta (dá para trocar).
  const suggested = useQuery({
    queryKey: ['reports', 'next-code', category?.id],
    queryFn: () => nextReportCode(category?.id ?? ''),
    enabled: Boolean(category) && (!found || Boolean(found.parent) || (found.category as ReportCategory).subcategories.length === 0),
    staleTime: 0,
    gcTime: 0,
  })
  const [typedCode, setTypedCode] = useState<string | null>(null)
  const code = typedCode ?? (suggested.data ? formatCode(suggested.data.code) : '')
  const [name, setName] = useState('')
  const [codeError, setCodeError] = useState<string | null>(null)
  const [sourceId, setSourceId] = useState('')
  const [output, setOutput] = useState<Output>('a4')
  const [nameError, setNameError] = useState<string | null>(null)
  const [sourceError, setSourceError] = useState<string | null>(null)

  const ready = readySources(sources.data)
  const single = ready.length === 1 ? ready[0] : undefined

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const number = parseCode(code)
    // O código é único na pasta (em outra pasta, o mesmo número pode).
    const owner =
      number === null ? undefined : (reports.data ?? []).find((r) => r.code === number && r.category?.id === category?.id)
    const codeProblem =
      number === null
        ? 'Informe um código de 001 a 999.'
        : owner
          ? `O código ${formatCode(number)} já é do relatório “${owner.name}” nesta pasta.`
          : null
    setCodeError(codeProblem)
    const clean = name.trim().replace(/\s+/g, ' ')
    let problem: string | null = null
    if (!clean) problem = 'Dê um nome ao relatório.'
    else if ((reports.data ?? []).some((r) => nameKey(r.name) === nameKey(clean))) {
      problem = 'Já existe um relatório com esse nome. Escolha outro.'
    }
    setNameError(problem)
    const source = single ?? ready.find((s) => s.id === sourceId)
    setSourceError(source ? null : 'Escolha o banco de dados.')
    if (!codeProblem && number !== null && !problem && source) {
      onDone({ code: number, name: clean, categoryId: category?.id ?? null, source, output })
    }
  }

  if (sources.isPending || categories.isPending) {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Carregando…
      </p>
    )
  }
  if (sources.isError) return <Alert variant="error">{authErrorMessage(sources.error)}</Alert>
  // Categoria com subcategorias não recebe relatório: ele nasce numa delas.
  const subfolders = found && !found.parent ? (found.category as ReportCategory).subcategories : []
  if (category && subfolders.length > 0) {
    return (
      <Alert variant="info">
        <p>“{category.name}” tem subcategorias: o relatório fica numa delas. Escolha onde criar:</p>
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {subfolders.map((sub) => (
            <li key={sub.id}>
              <Link to={`/relatorios/novo?categoria=${sub.id}`} className="font-medium underline">
                {sub.name}
              </Link>
            </li>
          ))}
        </ul>
      </Alert>
    )
  }
  if (!category) {
    return (
      <Alert variant="info">
        Todo relatório fica numa pasta. Abra a pasta onde ele vai ficar (em “Relatórios”, no menu) e clique em “Novo
        relatório” lá.{' '}
        <Link to="/relatorios" className="font-medium underline">
          Ver as pastas
        </Link>
      </Alert>
    )
  }
  if (ready.length === 0) {
    return (
      <Alert variant="warning">
        Ainda não há banco de dados com tabelas descobertas. Um administrador precisa conectar o banco e descobrir as
        tabelas antes.
      </Alert>
    )
  }

  return (
    <form onSubmit={submit} noValidate className="flex max-w-xl flex-col gap-5">
      <p className="flex items-center gap-2 text-sm text-slate-600">
        <Folder aria-hidden className="size-4 text-slate-500" />
        {where}
      </p>
      <FormField label="Código" error={codeError}>
        <Input
          value={code}
          onChange={(e) => setTypedCode(e.target.value.replace(/\D/g, ''))}
          inputMode="numeric"
          maxLength={3}
          className="w-24 font-mono"
        />
      </FormField>
      <FormField label="Nome do relatório" hint="Por exemplo: Colaboradores por cargo" error={nameError}>
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoFocus />
      </FormField>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1.5 text-sm font-medium text-slate-950">Formato</legend>
        <div role="radiogroup" aria-label="Formato" className="grid gap-2 sm:grid-cols-2">
          {OUTPUTS.map(({ value, label, hint, icon: Icon }) => {
            const on = output === value
            return (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => setOutput(value)}
                className={cn(
                  'flex items-start gap-3 rounded-xl border px-3.5 py-3 text-left outline-none transition focus-visible:ring-2 focus-visible:ring-brand-500',
                  on ? 'border-ink bg-selected' : 'border-slate-200 hover:border-slate-300 hover:bg-ink/[0.02]',
                )}
              >
                <Icon aria-hidden className={cn('mt-0.5 size-5 shrink-0', on ? 'text-ink' : 'text-slate-500')} />
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-ink">{label}</span>
                  <span className="mt-0.5 block text-xs text-slate-500">{hint}</span>
                </span>
              </button>
            )
          })}
        </div>
      </fieldset>
      {!single && (
        <FormField label="Banco de dados" hint="De onde vêm os dados do relatório." error={sourceError}>
          <Select value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
            <option value="" disabled>
              Escolha…
            </option>
            {ready.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name} ({item.kind_label} · {item.database})
              </option>
            ))}
          </Select>
        </FormField>
      )}
      <div className="flex justify-end gap-2 pt-1">
        <Link to={`/relatorios?categoria=${category.id}`} className={buttonVariants({ variant: 'secondary' })}>
          Cancelar
        </Link>
        <Button type="submit">Abrir o editor</Button>
      </div>
    </form>
  )
}
