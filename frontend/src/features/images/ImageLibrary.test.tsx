import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'
import { authenticatedAuth, renderPage } from '@/test/render'

import type { LibraryImage } from './api'
import { ImageLibrary } from './ImageLibrary'

const LOGO: LibraryImage = {
  id: 'img1',
  name: 'logo.png',
  content_type: 'image/png',
  size: 1200,
  width: 200,
  height: 80,
  created_at: '2026-09-29T12:00:00Z',
}

function setup(images: LibraryImage[], upload?: () => Response) {
  // O jsdom não tem URL.createObjectURL.
  Object.defineProperty(URL, 'createObjectURL', {
    value: () => 'blob:imagem',
    configurable: true,
  })
  const fetch = mockFetch((url, init) => {
    if (url.endsWith('/images') && init?.method === 'GET') return jsonResponse(200, images)
    if (url.includes('/images?name=') && init?.method === 'POST') return upload?.()
    if (url.endsWith('/content')) return new Response(new Blob(['x']), { status: 200 })
    return undefined
  })
  const onPick = vi.fn()
  renderPage(<ImageLibrary onPick={onPick} onClose={() => {}} />, {
    path: '/',
    auth: authenticatedAuth(['report:create']),
  })
  return { fetch, onPick }
}

const file = (name: string, type: string, size = 10) => new File([new Uint8Array(size)], name, { type })

afterEach(() => vi.unstubAllGlobals())

describe('biblioteca de imagens', () => {
  it('lista as imagens e usa a escolhida', async () => {
    const { onPick } = setup([LOGO])
    await userEvent.click(await screen.findByRole('button', { name: 'Usar “logo.png”' }))
    expect(onPick).toHaveBeenCalledWith(LOGO)
    // Sem report:edit, não aparece o remover.
    expect(screen.queryByRole('button', { name: /Remover/ })).not.toBeInTheDocument()
  })

  it('recusa no navegador o que não é PNG/JPEG ou passa de 2 MB', async () => {
    const { fetch } = setup([])
    await screen.findByText('Nenhuma imagem ainda.')
    const input = screen.getByLabelText('Arquivo de imagem')
    await userEvent.upload(input, file('foto.gif', 'image/gif'), {
      applyAccept: false,
    })
    expect(await screen.findByText('Envie uma imagem PNG ou JPEG.')).toBeInTheDocument()
    await userEvent.upload(input, file('grande.png', 'image/png', 2 * 1024 * 1024 + 1))
    expect(await screen.findByText('A imagem pode ter no máximo 2 MB.')).toBeInTheDocument()
    expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  })

  it('envia o arquivo cru e mostra a recusa do servidor', async () => {
    const { fetch, onPick } = setup([], () => errorResponse(422, 'invalid_image', 'O arquivo não é uma imagem PNG válida.'))
    await screen.findByText('Nenhuma imagem ainda.')
    await userEvent.upload(screen.getByLabelText('Arquivo de imagem'), file('logo.png', 'image/png'))
    expect(await screen.findByText('O arquivo não é uma imagem PNG válida.')).toBeInTheDocument()
    const post = fetch.mock.calls.find(([, init]) => init?.method === 'POST')
    expect(post?.[0]).toContain('/images?name=logo.png')
    expect(new Headers(post?.[1]?.headers).get('Content-Type')).toBe('image/png')
    expect(onPick).not.toHaveBeenCalled()
  })

  it('depois de enviar, já usa a imagem nova', async () => {
    const { onPick } = setup([], () => jsonResponse(201, LOGO))
    await screen.findByText('Nenhuma imagem ainda.')
    await userEvent.upload(screen.getByLabelText('Arquivo de imagem'), file('logo.png', 'image/png'))
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(LOGO))
  })
})
