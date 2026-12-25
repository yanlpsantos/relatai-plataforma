import { Alert } from '@/components/ui/alert'
import type { Issue } from '@/features/reports/types'

import type { Definition } from './definition'
import { type IssueTarget, locateIssue } from './issues'

interface Grouped {
  message: string
  targets: IssueTarget[]
}

/** A mesma frase em vários lugares (ex.: um campo desligado usado na coluna e no filtro) vira uma linha. */
function group(issues: Issue[], definition: Definition): Grouped[] {
  const byMessage = new Map<string, Grouped>()
  for (const issue of issues) {
    const item = byMessage.get(issue.message) ?? { message: issue.message, targets: [] }
    byMessage.set(issue.message, item)
    const target = locateIssue(definition, issue.path)
    if (target && !item.targets.some((t) => JSON.stringify(t) === JSON.stringify(target))) item.targets.push(target)
  }
  return [...byMessage.values()]
}

function IssueList({
  issues,
  definition,
  describe,
  onShow,
}: {
  issues: Issue[]
  definition: Definition
  describe: (target: IssueTarget) => string
  onShow: (target: IssueTarget) => void
}) {
  const link = (target: IssueTarget, label: string) => (
    <button type="button" onClick={() => onShow(target)} className="font-medium whitespace-nowrap underline underline-offset-2 hover:no-underline">
      {label}
    </button>
  )
  return (
    <ul className="mt-1 flex flex-col gap-0.5 pl-5">
      {group(issues, definition).map(({ message, targets }) => (
        <li key={message} className="list-disc">
          {message}{' '}
          {targets.length === 1 && targets[0] && link(targets[0], 'Mostrar onde')}
          {targets.length > 1 && (
            <span>
              Mostrar:{' '}
              {targets.map((target, index) => (
                <span key={index}>
                  {index > 0 && ' · '}
                  {link(target, describe(target))}
                </span>
              ))}
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

/** Pendências da conferência (atualizadas enquanto a pessoa edita), cada uma com o caminho até o lugar. */
export function IssuesNotice({
  errors,
  warnings,
  definition,
  describe,
  onShow,
}: {
  errors: Issue[]
  warnings: Issue[]
  definition: Definition
  /** Nome curto do lugar (“coluna “Salário””, “filtros”), quando a frase aparece em vários. */
  describe: (target: IssueTarget) => string
  onShow: (target: IssueTarget) => void
}) {
  const props = { definition, describe, onShow }
  return (
    <>
      {errors.length > 0 && (
        <Alert variant="warning">
          <p className="font-medium">Este relatório precisa de ajustes para rodar:</p>
          <IssueList issues={errors} {...props} />
        </Alert>
      )}
      {warnings.length > 0 && (
        <Alert variant="info">
          <p className="font-medium">{warnings.length === 1 ? 'Um aviso' : 'Avisos'} (não impedem de rodar):</p>
          <IssueList issues={warnings} {...props} />
        </Alert>
      )}
    </>
  )
}
