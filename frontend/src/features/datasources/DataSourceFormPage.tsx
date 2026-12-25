import { useQueryClient } from '@tanstack/react-query'
import { Lock, PlugZap, Trash2 } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { FormSection, PageHeader } from '@/components/ui/page'
import { PasswordInput } from '@/components/ui/password-input'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { ApiError } from '@/lib/api'

import { createDataSource, deleteDataSource, testDraftConnection, updateDataSource } from './api'
import { dataSourceKeys, useConnectorKinds, useDataSource } from './hooks'
import { kindCopy } from './kind-copy'
import { KindPicker } from './KindPicker'
import { TestResultPanel } from './TestResultPanel'
import type { ConnectionInput, ConnectionTest, ConnectorKind, DataSource, OracleIdentifier, SslMode } from './types'

type Field = 'name' | 'host' | 'port' | 'database' | 'username' | 'password'
type Errors = Partial<Record<Field, string>>

interface Values {
  kind: string
  name: string
  host: string
  port: string
  database: string
  username: string
  password: string
  ssl_mode: SslMode
  oracle_identifier: OracleIdentifier
}

const selectClass =
  'h-9 w-full rounded-lg border border-slate-200 bg-surface px-2.5 text-sm hover:border-slate-300 focus-visible:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-100'

function Section({ title, description, children }: { step: number; title: string; description?: string; children: ReactNode }) {
  return (
    <FormSection title={title} description={description}>
      {children}
    </FormSection>
  )
}

function HelpAside({ databaseHelp }: { databaseHelp: string }) {
  return (
    <aside className="flex flex-col gap-3 xl:sticky xl:top-16 xl:self-start">
      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5 text-sm">
        <h2 className="font-semibold text-slate-950">Onde encontro essas informações?</h2>
        <p className="mt-2 text-slate-500">Peça ao TI da sua empresa. Eles vão saber informar:</p>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-slate-500">
          <li>o endereço do servidor (ex.: 10.0.0.15 ou banco.empresa.com.br);</li>
          <li>a porta (em geral a padrão, já preenchida);</li>
          <li>{databaseHelp}</li>
          <li>um usuário e a senha.</li>
        </ul>
      </div>
      <div className="flex gap-3 rounded-2xl border border-slate-200 p-5 text-sm">
        <Lock aria-hidden className="mt-0.5 size-4 shrink-0 text-ink" />
        <div className="flex flex-col gap-2 text-slate-500">
          <p>
            <strong className="font-medium text-slate-950">O RelatAI só lê dados</strong>, nunca altera nada. Mesmo assim, peça um usuário
            somente leitura.
          </p>
          <p>A senha é guardada criptografada e nunca é exibida de novo.</p>
        </div>
      </div>
    </aside>
  )
}

function initialValues(source: DataSource | undefined, kinds: ConnectorKind[]): Values {
  const kind = kinds.find((k) => k.kind === (source?.kind ?? 'postgresql')) ?? kinds[0]
  return {
    kind: source?.kind ?? kind?.kind ?? 'postgresql',
    name: source?.name ?? '',
    host: source?.host ?? '',
    port: source ? String(source.port) : String(kind?.default_port ?? 5432),
    database: source?.database ?? '',
    username: source?.username ?? '',
    password: '',
    ssl_mode: source?.options.ssl_mode ?? kind?.ssl_modes[0] ?? 'prefer',
    oracle_identifier: source?.options.oracle_identifier ?? 'service_name',
  }
}

/** Converte erros de validação da API (422) em mensagens por campo. */
function fieldErrorsFrom(error: ApiError): Errors {
  const errors: Errors = {}
  if (!Array.isArray(error.details)) return errors
  for (const item of error.details as { loc?: unknown[]; msg?: string }[]) {
    const field = item.loc?.[1]
    if (typeof field === 'string' && item.msg) {
      errors[field as Field] = item.msg.replace(/^Value error, /, '')
    }
  }
  return errors
}

function DataSourceForm({ source, kinds }: { source?: DataSource; kinds: ConnectorKind[] }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const editing = Boolean(source)
  const [values, setValues] = useState<Values>(() => initialValues(source, kinds))
  const [errors, setErrors] = useState<Errors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<ConnectionTest | null>(null)
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)

  function update<K extends keyof Values>(field: K, value: Values[K]) {
    setValues((v) => ({ ...v, [field]: value }))
    setErrors((e) => ({ ...e, [field]: undefined }))
    setTestResult(null)
  }

  const kindInfo = kinds.find((k) => k.kind === values.kind)
  const copy = kindCopy(values.kind, values.oracle_identifier)

  function selectKind(kind: ConnectorKind) {
    setValues((v) => {
      const current = kinds.find((k) => k.kind === v.kind)
      // Porta e SSL seguem o novo banco, a não ser que o usuário tenha escolhido outro valor.
      const keepSsl = v.ssl_mode !== current?.ssl_modes[0] && kind.ssl_modes.includes(v.ssl_mode)
      return {
        ...v,
        kind: kind.kind,
        port: !v.port || v.port === String(current?.default_port) ? String(kind.default_port) : v.port,
        ssl_mode: keepSsl ? v.ssl_mode : (kind.ssl_modes[0] ?? 'prefer'),
      }
    })
    setErrors((e) => ({ ...e, database: undefined }))
    setTestResult(null)
  }

  function validate({ requireName }: { requireName: boolean }): Errors {
    const found: Errors = {}
    if (requireName && values.name.trim().length < 2) found.name = 'Dê um nome para a conexão.'
    if (!values.host.trim()) found.host = 'Informe o endereço do servidor.'
    const port = Number(values.port)
    if (!Number.isInteger(port) || port < 1 || port > 65535) found.port = 'Porta inválida.'
    if (!values.database.trim()) found.database = copy.databaseRequired
    if (!values.username.trim()) found.username = 'Informe o usuário.'
    if (!editing && !values.password) found.password = 'Informe a senha.'
    return found
  }

  function connectionInput(): ConnectionInput {
    return {
      kind: values.kind,
      host: values.host.trim(),
      port: Number(values.port),
      database: values.database.trim(),
      username: values.username.trim(),
      options: {
        ssl_mode: values.ssl_mode,
        ...(values.kind === 'oracle' ? { oracle_identifier: values.oracle_identifier } : {}),
      },
    }
  }

  function handleApiError(err: unknown) {
    if (err instanceof ApiError && err.code === 'name_taken') setErrors({ name: err.message })
    else if (err instanceof ApiError && err.code === 'validation_error') setErrors(fieldErrorsFrom(err))
    else if (err instanceof ApiError && err.code === 'password_required') setErrors({ password: err.message })
    else setFormError(authErrorMessage(err))
  }

  async function handleTest() {
    setFormError(null)
    const found = validate({ requireName: false })
    setErrors(found)
    if (Object.keys(found).length > 0) return
    setTesting(true)
    setTestResult(null)
    try {
      setTestResult(
        await testDraftConnection({
          ...connectionInput(),
          password: values.password || undefined,
          data_source_id: source?.id,
        }),
      )
    } catch (err) {
      handleApiError(err)
    } finally {
      setTesting(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    const found = validate({ requireName: true })
    setErrors(found)
    if (Object.keys(found).length > 0) return
    setSaving(true)
    try {
      const body = { ...connectionInput(), name: values.name.trim() }
      const saved = source
        ? await updateDataSource(source.id, { ...body, password: values.password || undefined })
        : await createDataSource({ ...body, password: values.password })
      await queryClient.invalidateQueries({ queryKey: dataSourceKeys.all })
      const state =
        saved.test && !saved.test.ok
          ? {
              notice: `A conexão “${saved.name}” foi salva, mas o teste falhou: ${saved.test.message} Você pode corrigir em Editar.`,
              variant: 'error',
            }
          : { notice: saved.test ? `Conexão “${saved.name}” salva e funcionando.` : 'Alterações salvas.' }
      navigate('/fontes', { state })
    } catch (err) {
      handleApiError(err)
      setSaving(false)
    }
  }

  async function handleDelete() {
    if (!source) return
    setDeleting(true)
    try {
      await deleteDataSource(source.id)
      await queryClient.invalidateQueries({ queryKey: dataSourceKeys.all })
      navigate('/fontes', { state: { notice: `Conexão “${source.name}” removida.` } })
    } catch (err) {
      setFormError(authErrorMessage(err))
      setDeleting(false)
    }
  }

  return (
    <div className="flex flex-col gap-10">
      <PageHeader title={editing ? 'Editar conexão' : 'Conectar banco de dados'} />

      <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_16rem]">
        <form onSubmit={handleSubmit} noValidate className="flex min-w-0 flex-col">
          <Section step={1} title="Tipo do banco de dados">
            <KindPicker kinds={kinds} value={values.kind} onChange={selectKind} />
          </Section>

          <Section step={2} title="Nome da conexão" description="É assim que ela vai aparecer para a sua equipe.">
            <FormField label="Nome" error={errors.name}>
              <Input placeholder="RH Produção…" value={values.name} onChange={(e) => update('name', e.target.value)} />
            </FormField>
          </Section>

          <Section step={3} title="Onde está o banco de dados">
            <div className="flex flex-col gap-4 sm:flex-row">
              <div className="flex-1">
                <FormField label="Endereço do servidor" error={errors.host} hint={copy.hostHint}>
                  <Input
                    autoComplete="off"
                    spellCheck={false}
                    value={values.host}
                    onChange={(e) => update('host', e.target.value)}
                  />
                </FormField>
              </div>
              <div className="sm:w-28">
                <FormField label="Porta" error={errors.port}>
                  <Input inputMode="numeric" value={values.port} onChange={(e) => update('port', e.target.value)} />
                </FormField>
              </div>
            </div>
            <FormField label={copy.databaseLabel} error={errors.database} hint={copy.databaseHint}>
              <Input
                autoComplete="off"
                spellCheck={false}
                value={values.database}
                onChange={(e) => update('database', e.target.value)}
              />
            </FormField>
          </Section>

          <Section step={4} title="Acesso" description="Usuário e senha do banco de dados (não são os seus dados de login no RelatAI).">
            <FormField label="Usuário" error={errors.username}>
              <Input
                autoComplete="off"
                spellCheck={false}
                value={values.username}
                onChange={(e) => update('username', e.target.value)}
              />
            </FormField>
            <FormField
              label="Senha"
              error={errors.password}
              hint={editing ? 'Deixe em branco para manter a senha atual.' : undefined}
            >
              <PasswordInput
                autoComplete="new-password"
                placeholder={editing ? '••••••••' : undefined}
                value={values.password}
                onChange={(e) => update('password', e.target.value)}
              />
            </FormField>
            <details className="group text-sm">
              <summary className="cursor-pointer text-slate-500 select-none hover:text-ink">Opções avançadas</summary>
              <div className="mt-3 flex max-w-sm flex-col gap-4">
                <FormField label="Conexão segura (SSL)" hint={copy.sslHint}>
                  <select
                    value={values.ssl_mode}
                    onChange={(e) => update('ssl_mode', e.target.value as SslMode)}
                    className={selectClass}
                  >
                    {(kindInfo?.ssl_modes ?? []).map((mode) => (
                      <option key={mode} value={mode}>
                        {copy.sslLabels[mode]}
                      </option>
                    ))}
                  </select>
                </FormField>
                {values.kind === 'oracle' && (
                  <FormField label="Identificar o banco pelo">
                    <select
                      value={values.oracle_identifier}
                      onChange={(e) => update('oracle_identifier', e.target.value as OracleIdentifier)}
                      className={selectClass}
                    >
                      <option value="service_name">Nome do serviço (recomendado)</option>
                      <option value="sid">SID (instalações antigas)</option>
                    </select>
                  </FormField>
                )}
              </div>
            </details>
          </Section>

          <div className="flex flex-col gap-3 border-t border-slate-200 pt-6">
            {testResult && <TestResultPanel result={testResult} />}
            {formError && <Alert variant="error">{formError}</Alert>}
          </div>

          <div className="flex flex-col-reverse gap-2 pt-3 sm:flex-row sm:justify-end">
            <Button type="button" variant="secondary" onClick={handleTest} disabled={testing || saving}>
              {testing ? <Spinner /> : <PlugZap aria-hidden className="size-4" />}
              {testing ? 'Testando…' : 'Testar conexão'}
            </Button>
            <Button type="submit" disabled={saving || testing}>
              {saving && <Spinner />}
              {saving ? 'Salvando…' : editing ? 'Salvar alterações' : 'Salvar conexão'}
            </Button>
          </div>
        </form>

        <HelpAside databaseHelp={copy.databaseHelp} />
      </div>

      {source && (
        <section className="flex max-w-3xl flex-col gap-3 border-t border-slate-200 pt-8">
          <div>
            <h2 className="text-lg font-semibold text-slate-950">Remover conexão</h2>
            <p className="mt-1 text-sm text-slate-500">
              O RelatAI deixa de acessar este banco. Nada é apagado no banco de dados da sua empresa.
            </p>
          </div>
          {confirmDelete ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm text-ink">Remover “{source.name}”?</span>
              <Button variant="danger" onClick={handleDelete} disabled={deleting}>
                {deleting && <Spinner />}
                Sim, remover
              </Button>
              <Button variant="secondary" onClick={() => setConfirmDelete(false)} disabled={deleting}>
                Cancelar
              </Button>
            </div>
          ) : (
            <Button variant="danger" className="self-start" onClick={() => setConfirmDelete(true)}>
              <Trash2 aria-hidden className="size-4" /> Remover conexão
            </Button>
          )}
        </section>
      )}
    </div>
  )
}

export function DataSourceFormPage() {
  const { id } = useParams()
  const kinds = useConnectorKinds()
  const existing = useDataSource(id)

  if (kinds.isPending || (id && existing.isPending)) {
    return (
      <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
        <Spinner /> Carregando…
      </div>
    )
  }
  if (kinds.isError || existing.isError) {
    return <Alert variant="error">{authErrorMessage(kinds.error ?? existing.error)}</Alert>
  }
  return <DataSourceForm key={existing.data?.id ?? 'nova'} source={existing.data} kinds={kinds.data} />
}
