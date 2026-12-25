import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { Draft } from './answers'
import { QuestionsForm } from './QuestionsForm'
import type { Question } from './types'

const question = (key: string, label: string, extra: Partial<Question> = {}): Question => ({
  key,
  label,
  type: 'text',
  required: false,
  multiple: false,
  options: null,
  default: null,
  ...extra,
})

const QUESTIONS = [
  question('nome', 'Nome'),
  question('desde', 'Admitidos desde', { type: 'date' }),
  question('situacao', 'Situação', { options: [{ value: 'A', label: 'Ativo' }, { value: 'D', label: 'Demitido' }] }),
  question('matriculas', 'Matrículas', { type: 'integer', multiple: true }),
]

function Form({ onRun }: { onRun: () => void }) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  return (
    <QuestionsForm
      questions={QUESTIONS}
      drafts={drafts}
      errors={{}}
      running={false}
      onChange={(key, value) => setDrafts((current) => ({ ...current, [key]: value }))}
      onRun={onRun}
    />
  )
}

describe('Filtros: Enter desce de campo', () => {
  it('vai de campo em campo, depois para “Rodar relatório”, e lá roda', async () => {
    const user = userEvent.setup()
    const onRun = vi.fn()
    render(<Form onRun={onRun} />)

    await user.click(screen.getByLabelText(/^Nome/))
    await user.keyboard('Ana{Enter}')
    expect(screen.getByLabelText(/^Admitidos desde/)).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByLabelText(/^Situação/)).toHaveFocus()
    await user.keyboard('{Enter}')
    const matriculas = screen.getByLabelText(/^Matrículas/)
    expect(matriculas).toHaveFocus()
    // Shift+Enter quebra a linha no campo de vários valores; Enter segue em frente.
    await user.keyboard('1016{Shift>}{Enter}{/Shift}1017')
    expect(matriculas).toHaveValue('1016\n1017')
    await user.keyboard('{Enter}')
    expect(screen.getByRole('button', { name: 'Rodar relatório' })).toHaveFocus()
    expect(onRun).not.toHaveBeenCalled()

    await user.keyboard('{Enter}')
    expect(onRun).toHaveBeenCalledTimes(1)
  })
})
