import { createContext, useContext } from 'react'

import type { Lookup } from './types'

/**
 * Onde a lupa das perguntas pesquisa: o relatório salvo (tela de rodar, agendamento) ou o documento
 * do editor (prévia). Sem provedor, as perguntas ficam sem a lupa.
 */
export const LookupContext = createContext<Lookup | null>(null)

export const useLookup = () => useContext(LookupContext)
