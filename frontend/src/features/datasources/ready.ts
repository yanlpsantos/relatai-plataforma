import type { DataSource } from './types'

/** Bancos que já têm as tabelas descobertas (os únicos em que dá para montar relatórios). */
export const readySources = (sources: DataSource[] | undefined) => (sources ?? []).filter((s) => s.discovered_at)
