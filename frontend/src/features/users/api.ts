import { useQuery } from '@tanstack/react-query'

import { apiRequest } from '@/lib/api'

export interface RoleOption {
  key: string
  name: string
  description: string
}

export type MemberStatus = 'active' | 'invited' | 'invite_expired' | 'inactive'

export interface Member {
  id: string
  full_name: string
  email: string
  roles: RoleOption[]
  status: MemberStatus
  is_you: boolean
  last_login_at: string | null
  invited_at: string | null
  invite_expires_at: string | null
}

export const userKeys = {
  all: ['users'] as const,
  members: ['users', 'members'] as const,
  roles: ['users', 'roles'] as const,
}

export function useMembers() {
  return useQuery({ queryKey: userKeys.members, queryFn: () => apiRequest<Member[]>('/users') })
}

export function useRoles() {
  return useQuery({ queryKey: userKeys.roles, queryFn: () => apiRequest<RoleOption[]>('/users/roles'), staleTime: 60_000 })
}

export function inviteMember(input: { full_name: string; email: string; role: string }): Promise<Member> {
  return apiRequest('/users/invitations', { method: 'POST', body: input })
}

export function resendInvitation(id: string): Promise<Member> {
  return apiRequest(`/users/${id}/invitation`, { method: 'POST' })
}

export function cancelInvitation(id: string): Promise<void> {
  return apiRequest(`/users/${id}/invitation`, { method: 'DELETE' })
}

export function changeRole(id: string, role: string): Promise<Member> {
  return apiRequest(`/users/${id}/role`, { method: 'PUT', body: { role } })
}

export function setActive(id: string, active: boolean): Promise<Member> {
  return apiRequest(`/users/${id}/${active ? 'activate' : 'deactivate'}`, { method: 'POST' })
}

export interface InvitationInfo {
  email: string
  full_name: string
  organization_name: string
}

export function checkInvitation(token: string): Promise<InvitationInfo> {
  return apiRequest('/auth/invitation/check', { method: 'POST', body: { token }, auth: false })
}

export function acceptInvitation(token: string, newPassword: string): Promise<{ email: string }> {
  return apiRequest('/auth/invitation/accept', {
    method: 'POST',
    body: { token, new_password: newPassword },
    auth: false,
  })
}
