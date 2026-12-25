import { beforeEach, describe, expect, it, vi } from 'vitest'

import { errorResponse, jsonResponse, mockFetch } from '@/test/http'

import { ApiError, apiRequest, getAccessToken, onSessionExpired, refreshAccessToken, setAccessToken } from './api'

const TOKEN = { access_token: 'novo-token', token_type: 'bearer', expires_in: 900 }

describe('apiRequest', () => {
  beforeEach(() => {
    setAccessToken(null)
    onSessionExpired(null)
  })

  it('envia o access token e o corpo JSON', async () => {
    setAccessToken('token-atual')
    const fetchMock = mockFetch(() => jsonResponse(200, { ok: true }))

    await expect(apiRequest('/reports', { method: 'POST', body: { name: 'X' } })).resolves.toEqual({ ok: true })

    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toBe('/api/v1/reports')
    const headers = init?.headers as Record<string, string>
    expect(headers.Authorization).toBe('Bearer token-atual')
    expect(headers['Content-Type']).toBe('application/json')
    expect(init?.body).toBe('{"name":"X"}')
  })

  it('converte o envelope de erro da API em ApiError', async () => {
    mockFetch(() => errorResponse(403, 'permission_denied', 'Sem permissão.'))

    const error = await apiRequest('/x', { auth: false }).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 403, code: 'permission_denied', message: 'Sem permissão.', requestId: 'req-test' })
  })

  it('renova a sessão uma vez após 401 e repete a requisição', async () => {
    setAccessToken('expirado')
    const fetchMock = mockFetch((url, init) => {
      if (url.endsWith('/auth/refresh')) return jsonResponse(200, TOKEN)
      const auth = (init?.headers as Record<string, string>).Authorization
      return auth === 'Bearer novo-token' ? jsonResponse(200, { ok: true }) : errorResponse(401, 'invalid_token', 'x')
    })

    await expect(apiRequest('/auth/me')).resolves.toEqual({ ok: true })
    expect(getAccessToken()).toBe('novo-token')
    const refreshCall = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/auth/refresh'))!
    expect((refreshCall[1]?.headers as Record<string, string>)['X-Requested-With']).toBe('relatai')
  })

  it('avisa que a sessão expirou quando a renovação falha', async () => {
    setAccessToken('expirado')
    const expired = vi.fn()
    onSessionExpired(expired)
    mockFetch((url) =>
      url.endsWith('/auth/refresh')
        ? errorResponse(401, 'invalid_session', 'Sessão expirada.')
        : errorResponse(401, 'invalid_token', 'Token inválido.'),
    )

    await expect(apiRequest('/auth/me')).rejects.toMatchObject({ status: 401 })
    expect(expired).toHaveBeenCalledOnce()
    expect(getAccessToken()).toBeNull()
  })

  it('compartilha uma única renovação entre chamadas concorrentes', async () => {
    let release!: () => void
    const gate = new Promise<void>((resolve) => (release = resolve))
    const fetchMock = mockFetch(async (url) => {
      if (url.endsWith('/auth/refresh')) {
        await gate
        return jsonResponse(200, TOKEN)
      }
      return undefined
    })

    const calls = [refreshAccessToken(), refreshAccessToken(), refreshAccessToken()]
    release()
    await expect(Promise.all(calls)).resolves.toEqual(['novo-token', 'novo-token', 'novo-token'])
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
