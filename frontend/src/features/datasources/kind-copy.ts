import type { OracleIdentifier, SslMode } from './types'

/** Textos do formulário que mudam conforme o banco escolhido. */
export interface KindCopy {
  hostHint: string
  databaseLabel: string
  databaseHint?: string
  databaseRequired: string
  /** Como pedir ao TI a informação do campo "banco" (quadro de ajuda). */
  databaseHelp: string
  sslLabels: Record<SslMode, string>
  sslHint?: string
}

const HOST_HINT = 'Ex.: 10.0.0.15 ou banco.empresa.com.br'

const DEFAULT: KindCopy = {
  hostHint: HOST_HINT,
  databaseLabel: 'Nome do banco de dados',
  databaseRequired: 'Informe o nome do banco de dados.',
  databaseHelp: 'o nome do banco de dados;',
  sslLabels: { prefer: 'Automática (recomendado)', require: 'Obrigatória', disable: 'Desativada' },
}

export function kindCopy(kind: string, oracleIdentifier: OracleIdentifier = 'service_name'): KindCopy {
  if (kind === 'sqlserver') {
    return {
      ...DEFAULT,
      hostHint: `${HOST_HINT}. Instância nomeada (SERVIDOR\\INSTANCIA)? Informe só o servidor e a porta da instância.`,
    }
  }
  if (kind === 'oracle') {
    const sid = oracleIdentifier === 'sid'
    return {
      ...DEFAULT,
      databaseLabel: sid ? 'SID' : 'Nome do serviço',
      databaseHint: sid
        ? 'Identificador da instância (ex.: ORCL).'
        : 'Ex.: ORCLPDB1. Se o TI passou um SID, troque em “Opções avançadas”.',
      databaseRequired: sid ? 'Informe o SID.' : 'Informe o nome do serviço.',
      databaseHelp: 'o nome do serviço (service name) ou o SID do banco;',
      sslLabels: { ...DEFAULT.sslLabels, disable: 'Desativada (padrão)', require: 'Obrigatória (TCPS)' },
      sslHint: 'A conexão segura do Oracle usa outra porta (em geral 2484): peça ao TI.',
    }
  }
  return DEFAULT
}
