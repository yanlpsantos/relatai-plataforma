export type DataSourceStatus = 'untested' | 'ok' | 'error'
export type SslMode = 'prefer' | 'require' | 'disable'
/** Oracle: o banco é identificado pelo nome do serviço (padrão) ou pelo SID. */
export type OracleIdentifier = 'service_name' | 'sid'

export interface ConnectorKind {
  kind: string
  label: string
  default_port: number
  /** Opções de conexão segura aceitas por este banco; a primeira é o padrão. */
  ssl_modes: SslMode[]
}

export interface ConnectionOptions {
  ssl_mode: SslMode
  oracle_identifier?: OracleIdentifier | null
}

export interface ConnectionInput {
  kind: string
  host: string
  port: number
  database: string
  username: string
  options: ConnectionOptions
}

export interface ConnectionTest {
  ok: boolean
  message: string
  category: string | null
  detail: string | null
  latency_ms: number | null
  server_version: string | null
  read_only: boolean | null
}

export interface DataSource extends ConnectionInput {
  id: string
  name: string
  kind_label: string
  has_password: boolean
  status: DataSourceStatus
  last_tested_at: string | null
  last_test_message: string | null
  last_test_category: string | null
  server_version: string | null
  read_only: boolean | null
  /** Última descoberta bem-sucedida das tabelas (null: nunca descoberta). */
  discovered_at: string | null
  discovered_table_count: number | null
  created_at: string
  updated_at: string
}

export interface DataSourceWithTest extends DataSource {
  test: ConnectionTest | null
}
