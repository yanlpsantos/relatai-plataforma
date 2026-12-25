import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'

import { moveReport } from './api'
import { categoryOptions, categoryPath } from './categories'
import { formatCode } from './code'
import { reportKeys } from './hooks'
import type { CategoriesOverview, ReportSummary } from './types'

/** “Mover para…”: escolher a pasta numa janelinha (não cria versão). */
export function MoveDialog({
  report,
  categories,
  onMoved,
  onClose,
}: {
  report: ReportSummary
  categories: CategoriesOverview
  onMoved: (text: string) => void
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const [target, setTarget] = useState('')
  const move = useMutation({
    mutationFn: (categoryId: string) => moveReport(report.id, categoryId),
    onSuccess: (moved) => {
      void queryClient.invalidateQueries({ queryKey: reportKeys.all })
      const where = `foi para “${moved.category ? categoryPath(moved.category) : ''}”`
      // O código já existia na pasta de destino: ele foi com o próximo livre de lá.
      const code =
        moved.code !== report.code
          ? ` com o código ${formatCode(moved.code)} (o ${formatCode(report.code)} já existia lá)`
          : ''
      onMoved(`“${moved.name}” ${where}${code}.`)
      onClose()
    },
  })
  // Pastas que recebem relatório (categoria com subcategorias, não: só as subcategorias dela).
  const options = categoryOptions(categories).filter((c) => c.id !== report.category?.id)
  return (
    <Dialog
      title="Mover para outra pasta"
      description={`${formatCode(report.code)} ${report.name}`}
      onClose={move.isPending ? undefined : onClose}
    >
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (target) move.mutate(target)
        }}
      >
        <FormField label="Pasta">
          <Select value={target} onChange={(e) => setTarget(e.target.value)} required>
            <option value="" disabled>
              Escolha a pasta…
            </option>
            {options.map((option) => (
              <option key={option.id} value={option.id} disabled={option.disabled}>
                {option.label}
              </option>
            ))}
          </Select>
        </FormField>
        {move.isError && <Alert variant="error">{authErrorMessage(move.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={move.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={!target || move.isPending}>
            {move.isPending && <Spinner />} Mover
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
