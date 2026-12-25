export interface RoleSummary {
  key: string
  name: string
}

export interface OrganizationSummary {
  id: string
  name: string
  slug: string
}

/** Resposta de GET /auth/me. */
export interface CurrentUser {
  id: string
  email: string
  full_name: string
  organization: OrganizationSummary
  roles: RoleSummary[]
  permissions: string[]
}
