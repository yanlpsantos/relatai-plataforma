import { useQuery } from '@tanstack/react-query'

import { apiFetch, apiRequest } from '@/lib/api'

export interface LibraryImage {
  id: string
  name: string
  content_type: 'image/png' | 'image/jpeg'
  size: number
  width: number
  height: number
  created_at: string
}

export const MAX_IMAGE_BYTES = 2 * 1024 * 1024
export const IMAGE_TYPES = ['image/png', 'image/jpeg']

export const imageKeys = {
  library: ['images'] as const,
  content: (id: string) => ['images', id, 'content'] as const,
}

export const listImages = () => apiRequest<LibraryImage[]>('/images')

export async function uploadImage(file: File): Promise<LibraryImage> {
  const response = await apiFetch(`/images?name=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    rawBody: file,
    rawType: file.type,
  })
  return (await response.json()) as LibraryImage
}

export const removeImage = (id: string) => apiRequest<void>(`/images/${id}`, { method: 'DELETE' })

/**
 * Endereço local da imagem (a rota exige login, então `<img src>` direto não serve). O conteúdo
 * de um id nunca muda: fica na memória enquanto a tela está aberta.
 */
export function useImageUrl(id: string | null) {
  return useQuery({
    queryKey: imageKeys.content(id ?? ''),
    queryFn: async () => URL.createObjectURL(await (await apiFetch(`/images/${id}/content`)).blob()),
    enabled: Boolean(id),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  })
}
