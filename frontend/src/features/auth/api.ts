import { apiRequest, CSRF_HEADERS, setAccessToken, type TokenResponse } from '@/lib/api'

import type { CurrentUser } from './types'

export async function login(email: string, password: string): Promise<void> {
  const data = await apiRequest<TokenResponse>('/auth/login', {
    method: 'POST',
    body: { email, password },
    auth: false,
  })
  setAccessToken(data.access_token)
}

export async function logout(): Promise<void> {
  try {
    await apiRequest<void>('/auth/logout', { method: 'POST', auth: false, headers: CSRF_HEADERS })
  } finally {
    setAccessToken(null)
  }
}

export function fetchCurrentUser(): Promise<CurrentUser> {
  return apiRequest<CurrentUser>('/auth/me')
}

export interface AuthConfig {
  signup_enabled: boolean
  /** Só em desenvolvimento: caixa local (Mailpit) que captura os e-mails. */
  dev_mailbox_url: string | null
}

export function fetchAuthConfig(): Promise<AuthConfig> {
  return apiRequest<AuthConfig>('/auth/config', { auth: false })
}

export interface SignupInput {
  full_name: string
  email: string
  password: string
  organization_name: string
}

export function signup(input: SignupInput): Promise<{ message: string }> {
  return apiRequest('/auth/signup', { method: 'POST', body: input, auth: false })
}

export interface VerifyEmailResult {
  status: 'verified' | 'already_verified'
  email: string
}

export function verifyEmail(token: string): Promise<VerifyEmailResult> {
  return apiRequest('/auth/verify-email', { method: 'POST', body: { token }, auth: false })
}

export function resendVerification(email: string): Promise<{ message: string }> {
  return apiRequest('/auth/resend-verification', { method: 'POST', body: { email }, auth: false })
}

export function forgotPassword(email: string): Promise<{ message: string }> {
  return apiRequest('/auth/password/forgot', { method: 'POST', body: { email }, auth: false })
}

export function checkResetToken(token: string): Promise<{ email: string }> {
  return apiRequest('/auth/password/reset/check', { method: 'POST', body: { token }, auth: false })
}

export function resetPassword(token: string, newPassword: string): Promise<{ email: string }> {
  return apiRequest('/auth/password/reset', {
    method: 'POST',
    body: { token, new_password: newPassword },
    auth: false,
  })
}

/** Troca a senha; o servidor encerra as outras sessões e devolve uma nova para este navegador. */
export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const data = await apiRequest<TokenResponse>('/auth/password/change', {
    method: 'POST',
    body: { current_password: currentPassword, new_password: newPassword },
  })
  setAccessToken(data.access_token)
}

export function revokeAllSessions(): Promise<void> {
  return apiRequest<void>('/auth/sessions/revoke-all', { method: 'POST' })
}
