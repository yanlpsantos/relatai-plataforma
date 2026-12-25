import { Monitor } from 'lucide-react'
import { useNavigate } from 'react-router'

import { PageHeader } from '@/components/ui/page'
import { useMediaQuery } from '@/lib/media'

import { DESKTOP_QUERY } from './desktop'
import { NewReportWizard } from './NewReportWizard'

/**
 * Novo relatório, no layout do sistema (menu e caminho no topo): código, nome e, com mais de um,
 * o banco. “Abrir o editor” leva ao editor em tela cheia com isso (o relatório só é criado ao
 * salvar lá).
 */
export function NewReportPage() {
  const navigate = useNavigate()
  const desktop = useMediaQuery(DESKTOP_QUERY)
  return (
    <div className="flex flex-col gap-10">
      <PageHeader title="Novo relatório" />
      {desktop ? (
        <NewReportWizard onDone={(wizard) => navigate('/relatorios/novo/editor', { state: { wizard } })} />
      ) : (
        <div className="flex max-w-md items-start gap-3 text-sm text-slate-600">
          <Monitor aria-hidden className="mt-0.5 size-5 shrink-0 text-slate-500" />
          <p>
            <span className="font-medium text-ink">Para montar relatórios, use um computador.</span> O editor precisa de uma
            tela maior. No celular, você pode ver a lista e rodar os relatórios.
          </p>
        </div>
      )}
    </div>
  )
}
