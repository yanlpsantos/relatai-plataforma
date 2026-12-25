export type LogicalType = 'text' | 'integer' | 'decimal' | 'date' | 'datetime' | 'time' | 'boolean' | 'binary' | 'other'

export interface SchemaSummary {
  name: string
  tables: number
  views: number
}

export interface ColumnChange {
  column: string
  before: string
  after: string
}

export interface Changes {
  added_tables: string[]
  removed_tables: string[]
  added_columns: string[]
  removed_columns: string[]
  changed_columns: ColumnChange[]
  truncated: boolean
}

export interface Discovery {
  id: string
  created_at: string
  status: 'ok' | 'error'
  schemas: string[]
  include_views: boolean
  table_count: number
  view_count: number
  column_count: number
  duration_ms: number | null
  error_category: string | null
  error_message: string | null
  error_detail: string | null
  /** Diferenças em relação à descoberta anterior; null na primeira. */
  changes: Changes | null
}

/** O que a pessoa ajusta por cima do que veio do banco. */
export interface Curated {
  /** Nome amigável; null = usar o nome técnico. */
  label: string | null
  description: string | null
  /** "Usar nos relatórios". */
  enabled: boolean
  /** Nome/descrição ajustados por uma pessoa (a redescoberta não mexe mais). */
  edited: boolean
  /** Nome/descrição vieram de uma sugestão da IA aprovada. */
  from_ai?: boolean
}

export interface TableSummary extends Curated {
  id: string
  schema_name: string
  name: string
  kind: 'table' | 'view'
  comment: string | null
  column_count: number
  removed: boolean
}

export interface Catalog {
  last_discovery: Discovery | null
  tables: TableSummary[]
}

export interface Column extends Curated {
  id: string
  name: string
  position: number
  data_type: string
  logical_type: LogicalType
  nullable: boolean
  primary_key: boolean
  comment: string | null
  removed: boolean
}

export interface LinkColumn {
  name: string
  label: string | null
}

/** Ligação muitos-para-um: cada registro de `from_table` aponta para um de `to_table`. */
export interface Relationship {
  id: string
  /** ai: sugerida pela IA e aprovada por uma pessoa. */
  origin: 'declared' | 'manual' | 'ai'
  /** Nome que a pessoa vê: o dado por alguém ou o automático. */
  name: string
  custom_name: string | null
  enabled: boolean
  /** Do banco, mas sumiu na última descoberta. */
  removed: boolean
  /** Algum campo ou tabela não existe mais: a ligação não funciona. */
  broken: boolean
  type_mismatch: boolean
  from_table_id: string
  from_table: string
  from_table_name: string
  to_table_id: string
  to_table: string
  to_table_name: string
  pairs: { from_column: LinkColumn; to_column: LinkColumn }[]
}

/** Ligação do banco para uma tabela fora das áreas descobertas. */
export interface ExternalLink {
  columns: string[]
  other_schema: string
  other_table: string
  other_columns: string[]
}

export interface TableDetail extends TableSummary {
  columns: Column[]
  references: Relationship[]
  referenced_by: Relationship[]
  external_references: ExternalLink[]
}

export interface CuratedUpdate {
  label?: string | null
  description?: string | null
  enabled?: boolean
}

export interface TableUpdate extends CuratedUpdate {
  columns?: (CuratedUpdate & { id: string })[]
}

export interface RelationshipCreate {
  from_table_id: string
  to_table_id: string
  pairs: { from_column: string; to_column: string }[]
  name?: string | null
}

export interface RelationshipUpdate {
  name?: string | null
  enabled?: boolean
}

/** “Estudar o banco com a IA”: um estudo e o andamento. */
export interface Study {
  id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  prefix: string | null
  created_at: string
  finished_at: string | null
  table_count: number
  done_count: number
  suggestion_count: number
  pending_count: number
  model: string | null
  error: string | null
}

export interface StudyState {
  /** Quantas tabelas sem nome seriam estudadas agora (com o começo de nome pedido). */
  candidates: number
  max_tables: number
  ai_available: boolean
  study: Study | null
}

export interface SuggestedItem {
  id: string
  /** Vazio na sugestão da própria tabela. */
  column: string
  label: string | null
  description: string | null
  status: string
}

export interface SuggestedLink {
  id: string
  name: string
  to_table: string
  to_table_name: string
  pairs: string[]
  status: string
}

export interface TableSuggestions {
  table_id: string
  table_name: string
  schema_name: string
  table: SuggestedItem | null
  columns: SuggestedItem[]
  links: SuggestedLink[]
}

export interface DecideResult {
  accepted: number
  rejected: number
  skipped: string[]
}
