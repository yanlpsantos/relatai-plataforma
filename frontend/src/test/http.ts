import { vi } from 'vitest'

/** Resposta JSON no formato que a API devolve. */
export function jsonResponse(status: number, body?: unknown, headers: Record<string, string> = {}): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

export function errorResponse(status: number, code: string, message: string): Response {
  return jsonResponse(status, { error: { code, message, request_id: 'req-test' } })
}

type Route = (
  url: string,
  init: RequestInit | undefined,
) => Response | undefined | Promise<Response | undefined>

/** Substitui `fetch` por um roteador simples; rotas não tratadas falham o teste. */
export function mockFetch(route: Route) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const response = await route(url, init)
    if (!response) throw new Error(`fetch não esperado: ${init?.method ?? 'GET'} ${url}`)
    return response
  })
  vi.stubGlobal('fetch', fn)
  return fn
}
