import { useMutation } from '@tanstack/react-query'
import { ChevronDown, Download, FileDown, FileSpreadsheet, X } from 'lucide-react'

import { Spinner } from '@/components/ui/spinner'
import { useMenu } from '@/components/ui/use-menu'
import { saveFile } from '@/lib/download'
import { cn } from '@/lib/utils'

import { exportReport, type ExportKind } from './api'
import { runError } from './run-error'
import type { RunInput } from './types'

const OPTIONS: { kind: ExportKind; label: string; hint: string; busy: string; icon: typeof FileDown }[] = [
  {
    kind: 'pdf',
    label: 'PDF',
    hint: 'Para imprimir ou enviar · até 5.000 registros por tabela',
    busy: 'Gerando PDF…',
    icon: FileDown,
  },
  {
    kind: 'excel',
    label: 'Excel',
    hint: 'Planilha simples para trabalhar com os dados · até 50.000 registros',
    busy: 'Gerando Excel…',
    icon: FileSpreadsheet,
  },
]

const count = (n: number) => n.toLocaleString('pt-BR')

/** “Exportar”: abre as opções (PDF, Excel) e baixa com as mesmas respostas da tela. Relatório
 *  feito para planilha (`excelOnly`): um botão só, “Baixar Excel”. */
export function ExportMenu({ reportId, input, excelOnly = false }: { reportId: string; input: RunInput; excelOnly?: boolean }) {
  const { open, setOpen, root } = useMenu()
  const download = useMutation({
    mutationFn: (kind: ExportKind) => exportReport(reportId, kind, input),
    onSuccess: ({ blob, filename }) => saveFile(blob, filename),
  })

  const choose = (kind: ExportKind) => {
    setOpen(false)
    download.mutate(kind)
  }
  const pending = download.isPending ? OPTIONS.find((o) => o.kind === download.variables) : undefined
  const cut = download.isSuccess ? download.data.cut : null

  const message = cut
    ? download.variables === 'pdf'
      ? `O PDF trouxe ${count(cut.shown)} de ${count(cut.total)} registros (o limite do PDF). Para ver mais, exporte em Excel.`
      : `O Excel trouxe ${count(cut.shown)} de ${count(cut.total)} registros (o limite do Excel). Filtre mais para trazer tudo.`
    : download.isError
      ? runError(download.error).message
      : null

  return (
    <div className="relative">
      {/* Avisos (limite atingido, erro) num balão logo abaixo do botão. */}
      {message && !open && (
        <div
          role={download.isError ? 'alert' : 'status'}
          className={cn(
            'absolute top-full right-0 z-20 mt-2 flex w-max max-w-[min(28rem,90vw)] items-start gap-2 rounded-lg border bg-white px-3 py-2 text-xs shadow-lg',
            download.isError ? 'border-red-200 text-red-700' : 'border-amber-200 text-amber-800',
          )}
        >
          <span>{message}</span>
          <button type="button" aria-label="Fechar aviso" onClick={() => download.reset()} className="text-slate-400 hover:text-ink">
            <X aria-hidden className="size-3.5" />
          </button>
        </div>
      )}
      <div ref={root} className="relative">
        {excelOnly ? (
          <button
            type="button"
            onClick={() => download.mutate('excel')}
            disabled={download.isPending}
            className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 hover:text-ink disabled:opacity-60 disabled:hover:bg-transparent"
          >
            {pending ? <Spinner /> : <FileSpreadsheet aria-hidden className="size-4 text-slate-500" />}
            {pending ? pending.busy : 'Baixar Excel'}
          </button>
        ) : (
          <button
            type="button"
            aria-haspopup="menu"
            aria-expanded={open}
            onClick={() => setOpen((value) => !value)}
            disabled={download.isPending}
            className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 hover:text-ink disabled:opacity-60 disabled:hover:bg-transparent"
          >
            {pending ? <Spinner /> : <Download aria-hidden className="size-4 text-slate-500" />}
            {pending ? pending.busy : 'Exportar'}
            {!pending && <ChevronDown aria-hidden className="size-3.5 text-slate-500" />}
          </button>
        )}
        {open && !excelOnly && (
          <div
            role="menu"
            aria-label="Exportar como"
            className="absolute right-0 z-20 mt-2 w-72 rounded-lg border border-slate-200 bg-white p-1 shadow-lg"
          >
            {OPTIONS.map(({ kind, label, hint, icon: Icon }) => (
              <button
                key={kind}
                type="button"
                role="menuitem"
                onClick={() => choose(kind)}
                className="flex w-full items-start gap-3 rounded-md px-3 py-2 text-left outline-none hover:bg-slate-50 focus-visible:bg-slate-100"
              >
                <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-slate-500" />
                <span>
                  <span className="block text-sm font-medium text-ink">{label}</span>
                  <span className="block text-xs text-slate-500">{hint}</span>
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
