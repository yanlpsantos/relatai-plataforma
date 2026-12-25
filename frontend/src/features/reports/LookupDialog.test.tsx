import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { Draft } from './answers'
import { LookupContext } from './lookup'
import { QuestionControl } from './QuestionsForm'
import type { Lookup, LookupPage, Question } from './types'

const MATRICULAS: Question = {
  key: 'matriculas',
  label: 'Matrículas',
  type: 'integer',
  required: false,
  multiple: true,
  options: null,
  default: null,
  lookup: true,
}

const people = Array.from({ length: 60 }, (_, i) => ({ value: 1001 + i, label: `Pessoa ${1001 + i}` }))

/** O banco fictício: 60 pessoas, 50 por página, busca pelo número ou pelo nome. */
const fakeLookup = vi.fn<Lookup>(async (_key, search, offset) => {
  const found = people.filter((p) => !search || String(p.value).includes(search) || p.label.toLowerCase().includes(search.toLowerCase()))
  const page: LookupPage = { value_title: 'Matrícula', label_title: 'Nome completo', items: found.slice(offset, offset + 50), has_more: found.length > offset + 50 }
  return page
})

function Field({ question, initial = '', lookup = fakeLookup }: { question: Question; initial?: string; lookup?: Lookup | null }) {
  const [value, setValue] = useState<Draft>(initial)
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <LookupContext value={lookup}>
        <label htmlFor="campo">{question.label}</label>
        <QuestionControl id="campo" question={question} value={value} onChange={setValue} />
      </LookupContext>
    </QueryClientProvider>
  )
}

describe('Pergunta de vários valores com a lupa', () => {
  it('digita com vírgulas, escolhe na lupa (com busca e “mostrar mais”) e continua editável', async () => {
    const user = userEvent.setup()
    render(<Field question={MATRICULAS} initial="1003, 9999" />)
    const field = screen.getByLabelText('Matrículas')
    expect(screen.getByText('2 valores')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Pesquisar Matrículas' }))
    const dialog = await screen.findByRole('dialog', { name: 'Escolher Matrículas' })
    const list = await within(dialog).findByRole('listbox', { name: 'Matrículas' })
    expect(fakeLookup).toHaveBeenLastCalledWith('matriculas', '', 0)
    expect(within(list).getAllByRole('option')).toHaveLength(50)
    // O que já estava no campo começa marcado (9999 não está na página, mas continua escolhido).
    expect(within(list).getByRole('option', { name: /1003/ })).toHaveAttribute('aria-selected', 'true')
    expect(within(dialog).getByText(/^2 selecionados/)).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Mostrar mais' }))
    await waitFor(() => expect(within(list).getAllByRole('option')).toHaveLength(60))
    expect(fakeLookup).toHaveBeenLastCalledWith('matriculas', '', 50)

    await user.type(within(dialog).getByRole('searchbox', { name: 'Pesquisar' }), 'pessoa 105')
    await waitFor(() => expect(fakeLookup).toHaveBeenLastCalledWith('matriculas', 'pessoa 105', 0))
    const found = await within(dialog).findAllByRole('option')
    expect(found.map((o) => o.textContent)).toEqual(Array.from({ length: 10 }, (_, i) => `${1050 + i}Pessoa ${1050 + i}`))
    await user.click(within(dialog).getByRole('option', { name: /1051/ }))
    await user.click(within(dialog).getByRole('option', { name: /1052/ }))
    expect(within(dialog).getByText(/^4 selecionados/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Usar os selecionados' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(field).toHaveValue('1003, 9999, 1051, 1052')
    await user.type(field, ', 2000')
    expect(field).toHaveValue('1003, 9999, 1051, 1052, 2000')
    expect(screen.getByText('5 valores')).toBeInTheDocument()
  })

  it('um valor só: escolhe um registro; sem lupa quando a pergunta não tem ou não há onde pesquisar', async () => {
    const user = userEvent.setup()
    const single = { ...MATRICULAS, key: 'matricula', label: 'Matrícula', multiple: false }
    const { unmount } = render(<Field question={single} />)
    await user.click(screen.getByRole('button', { name: 'Pesquisar Matrícula' }))
    const dialog = await screen.findByRole('dialog', { name: 'Escolher Matrícula' })
    await within(dialog).findAllByRole('option')
    await user.click(within(dialog).getByRole('option', { name: /1002/ }))
    await user.click(within(dialog).getByRole('option', { name: /1004/ }))
    expect(within(dialog).getByText('1 selecionado')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Usar este' }))
    expect(screen.getByLabelText('Matrícula')).toHaveValue('1004')
    unmount()

    const { unmount: second } = render(<Field question={{ ...single, lookup: false }} />)
    expect(screen.queryByRole('button', { name: /Pesquisar/ })).not.toBeInTheDocument()
    second()
    render(<Field question={single} lookup={null} />)
    expect(screen.queryByRole('button', { name: /Pesquisar/ })).not.toBeInTheDocument()
  })

  it('pergunta com lista de opções e vários valores: o mesmo campo, e a lupa mostra a lista em tabela', async () => {
    const user = userEvent.setup()
    const options = Array.from({ length: 90 }, (_, i) => ({ value: 1001 + i, label: String(1001 + i) }))
    options[1] = { value: 1002, label: 'Ana Souza' }
    render(<Field question={{ ...MATRICULAS, options, lookup: false }} lookup={null} />)
    // Nada de uma caixinha por opção: um campo de texto, com a lupa.
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    const field = screen.getByLabelText('Matrículas')
    await user.click(screen.getByRole('button', { name: 'Pesquisar Matrículas' }))
    const dialog = await screen.findByRole('dialog', { name: 'Escolher Matrículas' })
    expect(await within(dialog).findAllByRole('option')).toHaveLength(50)
    expect(within(dialog).getByText('Valor')).toBeInTheDocument()
    expect(within(dialog).getByText('Nome')).toBeInTheDocument()
    await user.type(within(dialog).getByRole('searchbox', { name: 'Pesquisar' }), 'souza')
    await waitFor(() => expect(within(dialog).getAllByRole('option')).toHaveLength(1))
    await user.click(within(dialog).getByRole('option', { name: /Ana Souza/ }))
    await user.click(within(dialog).getByRole('button', { name: 'Usar os selecionados' }))
    expect(field).toHaveValue('1002')
    expect(fakeLookup).not.toHaveBeenCalledWith('matriculas', 'souza', 0) // a lista, não o banco
  })

  it('pergunta com lista e pesquisa no banco: a lupa traz o nome do cadastro', async () => {
    const user = userEvent.setup()
    fakeLookup.mockClear()
    const options = [1001, 1002, 1003].map((value) => ({ value, label: String(value) }))
    render(<Field question={{ ...MATRICULAS, options, lookup: true }} />)
    await user.click(screen.getByRole('button', { name: 'Pesquisar Matrículas' }))
    const dialog = await screen.findByRole('dialog', { name: 'Escolher Matrículas' })
    expect(await within(dialog).findByRole('option', { name: /1002.*Pessoa 1002/ })).toBeInTheDocument()
    expect(within(dialog).getByText('Nome completo')).toBeInTheDocument()
    expect(fakeLookup).toHaveBeenCalledWith('matriculas', '', 0)
  })
})
