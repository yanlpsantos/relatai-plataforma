import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2, Upload } from 'lucide-react'
import { useRef, useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Spinner } from '@/components/ui/spinner'
import { authErrorMessage } from '@/features/auth/errors'
import { useCan } from '@/features/auth/permissions'
import { ApiError } from '@/lib/api'

import { IMAGE_TYPES, type LibraryImage, MAX_IMAGE_BYTES, imageKeys, listImages, removeImage, uploadImage, useImageUrl } from './api'

function Thumb({ image, onPick, canRemove }: { image: LibraryImage; onPick: () => void; canRemove: boolean }) {
  const url = useImageUrl(image.id)
  const queryClient = useQueryClient()
  const remove = useMutation({
    mutationFn: () => removeImage(image.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: imageKeys.library }),
  })
  return (
    <li className="group relative flex flex-col overflow-hidden rounded-md border border-slate-200 bg-white">
      <button type="button" onClick={onPick} className="flex aspect-[4/3] items-center justify-center bg-slate-50 p-2 outline-none hover:bg-brand-50 focus-visible:ring-2 focus-visible:ring-brand-500" aria-label={`Usar “${image.name}”`}>
        {url.data ? <img src={url.data} alt="" className="max-h-full max-w-full object-contain" /> : <Spinner />}
      </button>
      <span className="truncate px-2 py-1 text-xs text-slate-600" title={image.name}>
        {image.name}
      </span>
      {canRemove && (
        <button
          type="button"
          aria-label={`Remover “${image.name}” da biblioteca`}
          title="Remover da biblioteca (relatórios que já usam continuam mostrando)"
          onClick={() => remove.mutate()}
          disabled={remove.isPending}
          className="absolute top-1 right-1 flex size-7 items-center justify-center rounded-md bg-white/90 text-slate-500 opacity-0 shadow-sm group-hover:opacity-100 hover:text-red-700 focus-visible:opacity-100"
        >
          <Trash2 aria-hidden className="size-3.5" />
        </button>
      )}
    </li>
  )
}

/** Biblioteca de imagens da organização: envia uma vez, usa em vários relatórios. */
export function ImageLibrary({ onPick, onClose }: { onPick: (image: LibraryImage) => void; onClose: () => void }) {
  const queryClient = useQueryClient()
  const canRemove = useCan('report:edit')
  const images = useQuery({ queryKey: imageKeys.library, queryFn: listImages })
  const input = useRef<HTMLInputElement>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const upload = useMutation({
    mutationFn: uploadImage,
    onSuccess: (image) => {
      void queryClient.invalidateQueries({ queryKey: imageKeys.library })
      onPick(image)
    },
    onError: (error) => setProblem(error instanceof ApiError && error.status < 500 ? error.message : authErrorMessage(error)),
  })

  const choose = (file: File | undefined) => {
    setProblem(null)
    if (!file) return
    if (!IMAGE_TYPES.includes(file.type)) return setProblem('Envie uma imagem PNG ou JPEG.')
    if (file.size > MAX_IMAGE_BYTES) return setProblem('A imagem pode ter no máximo 2 MB.')
    upload.mutate(file)
  }

  return (
    <Dialog title="Imagens da organização" description="Envie o logo uma vez e use em vários relatórios. PNG ou JPEG, até 2 MB." onClose={onClose}>
      <div className="flex flex-col gap-3">
        <input
          ref={input}
          type="file"
          accept="image/png,image/jpeg"
          className="sr-only"
          aria-label="Arquivo de imagem"
          onChange={(e) => {
            choose(e.target.files?.[0])
            e.target.value = ''
          }}
        />
        <Button variant="secondary" className="self-start" onClick={() => input.current?.click()} disabled={upload.isPending}>
          {upload.isPending ? <Spinner /> : <Upload aria-hidden className="size-4" />} Enviar imagem
        </Button>
        {problem && <Alert variant="error">{problem}</Alert>}
        {images.isPending ? (
          <p role="status" className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner /> Carregando…
          </p>
        ) : images.isError ? (
          <Alert variant="error">{authErrorMessage(images.error)}</Alert>
        ) : images.data.length === 0 ? (
          <p className="text-sm text-slate-600">Nenhuma imagem ainda.</p>
        ) : (
          <ul className="grid max-h-80 grid-cols-3 gap-2 overflow-y-auto p-0.5">
            {images.data.map((image) => (
              <Thumb key={image.id} image={image} onPick={() => onPick(image)} canRemove={canRemove} />
            ))}
          </ul>
        )}
      </div>
    </Dialog>
  )
}
