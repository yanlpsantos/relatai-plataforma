import { render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useUnsavedChangesWarning } from './unsaved-changes'

function Guarded() {
  useUnsavedChangesWarning(true)
  return (
    <>
      <a href="/relatorios">Sair</a>
      <a href="blob:arquivo" download="dados.csv">
        Baixar
      </a>
    </>
  )
}

describe('useUnsavedChangesWarning', () => {
  afterEach(() => vi.restoreAllMocks())

  it('pergunta antes de sair, mas não ao baixar um arquivo', () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const { getByText } = render(<Guarded />)
    const download = new MouseEvent('click', { bubbles: true, cancelable: true })
    getByText('Baixar').dispatchEvent(download)
    expect(confirm).not.toHaveBeenCalled()
    const leave = new MouseEvent('click', { bubbles: true, cancelable: true })
    getByText('Sair').dispatchEvent(leave)
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(leave.defaultPrevented).toBe(true)
  })
})
