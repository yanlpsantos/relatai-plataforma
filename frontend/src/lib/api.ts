/**
 * Cliente HTTP da API do RelatAI.
 *
 * - O access token (JWT curto) vive só em memória — nunca em localStorage.
 * - O refresh token fica num cookie httpOnly que o JavaScript não lê; renovar a sessão é um
 *   POST /auth/refresh com o cabeçalho anti-CSRF.
 * - Um 401 dispara uma única renovação (compartilhada entre chamadas concorrentes e, via
 *   Web Locks, entre abas) e a requisição é repetida uma vez.
 */

export const API_BASE = '/api/v1'
const CSRF_HEADERS = { 'X-Requested-With': 'relatai' }

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown
  readonly requestId: string | null

  constructor(status: number, code: string, message: string, details?: unknown, requestId?: string | null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.requestId = requestId ?? null
  }
}

interface ErrorEnvelope {
  error?: { code?: string; message?: string; details?: unknown; request_id?: string | null }
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

let accessToken: string | null = null
let refreshInFlight: Promise<string | null> | null = null
let sessionExpiredHandler: (() => void) | null = null

export function setAccessToken(token: string | null): void {
  accessToken = token
}

export function getAccessToken(): string | null {
  return accessToken
}

/** Chamado quando a sessão não pode mais ser renovada (ex.: refresh token expirado/revogado). */
export function onSessionExpired(handler: (() => void) | null): void {
  sessionExpiredHandler = handler
}

async function toApiError(response: Response): Promise<ApiError> {
  let envelope: ErrorEnvelope = {}
  try {
    envelope = (await response.json()) as ErrorEnvelope
  } catch {
    // corpo vazio ou não-JSON (ex.: proxy fora do ar)
  }
  const error = envelope.error ?? {}
  return new ApiError(
    response.status,
    error.code ?? 'http_error',
    error.message ?? 'Não foi possível completar a requisição.',
    error.details,
    error.request_id ?? response.headers.get('X-Request-ID'),
  )
}

async function performRefresh(): Promise<string | null> {
  const response = await fetch(`${API_BASE}/auth/refresh`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: CSRF_HEADERS,
  })
  if (!response.ok) {
    accessToken = null
    return null
  }
  const data = (await response.json()) as TokenResponse
  accessToken = data.access_token
  return accessToken
}

/** Renova o access token. Chamadas concorrentes compartilham a mesma renovação. */
export function refreshAccessToken(): Promise<string | null> {
  if (!refreshInFlight) {
    const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined
    const run = locks ? locks.request('relatai-auth-refresh', performRefresh) : performRefresh()
    refreshInFlight = run
      .catch(() => {
        accessToken = null
        return null
      })
      .finally(() => {
        refreshInFlight = null
      })
  }
  return refreshInFlight
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  /** Envia o access token e tenta renovar a sessão em caso de 401 (padrão: true). */
  auth?: boolean
  /** Cabeçalhos extras (ex.: anti-CSRF nas rotas que usam o cookie). */
  headers?: Record<string, string>
  signal?: AbortSignal
}

/**
 * Requisição autenticada (renova a sessão uma vez em caso de 401) que devolve a `Response` crua;
 * erros viram `ApiError`. `rawBody` manda um arquivo como está, com o `Content-Type` informado.
 */
export async function apiFetch(
  path: string,
  options: RequestOptions & { rawBody?: Blob; rawType?: string } = {},
  retried = false,
): Promise<Response> {
  const { method = 'GET', body, auth = true, headers = {}, signal, rawBody, rawType } = options
  const requestHeaders: Record<string, string> = { Accept: 'application/json', ...headers }
  if (body !== undefined) requestHeaders['Content-Type'] = 'application/json'
  if (rawBody !== undefined && rawType) requestHeaders['Content-Type'] = rawType
  if (auth && accessToken) requestHeaders.Authorization = `Bearer ${accessToken}`

  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers: requestHeaders,
    body: rawBody ?? (body === undefined ? undefined : JSON.stringify(body)),
    credentials: 'same-origin',
    signal,
  })

  if (response.status === 401 && auth && !retried) {
    const token = await refreshAccessToken()
    if (token) return apiFetch(path, options, true)
    sessionExpiredHandler?.()
  }
  if (!response.ok) throw await toApiError(response)
  return response
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await apiFetch(path, options)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export { CSRF_HEADERS }
