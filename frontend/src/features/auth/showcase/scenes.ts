/** Pedidos de exemplo da vitrine (base de RH, como a de demonstração do sistema). */
export interface Scene {
  /** Como o relatório aparece na folha: documento (PDF) ou planilha (Excel). */
  format: 'pdf' | 'excel'
  /** Nome do arquivo e a fórmula na barra (planilha). */
  file?: string
  formula?: string
  prompt: string
  tables: [string, string]
  /** Como as duas tabelas se ligam: o campo da primeira e o da segunda (ex.: departamento_id = id). */
  link: [string, string]
  filters: string[]
  title: string
  subtitle: string
  cols: string[]
  rows: string[][]
  /** Coluna com barra de dados (o valor da linha comparado ao maior). */
  bar: number
  total: string[]
  time: string
  kpi: { label: string; value: string; note: string }
}

export const SCENES: Scene[] = [
  {
    format: 'pdf',
    prompt: 'Colaboradores ativos por departamento, admitidos desde 2024',
    tables: ['colaboradores', 'departamentos'],
    link: ['departamento_id', 'id'],
    filters: ['situação = Ativo', 'admissão ≥ 01/01/2024', 'por departamento'],
    title: 'Colaboradores ativos por departamento',
    subtitle: 'Admitidos desde 01/01/2024 · RH Produção',
    cols: ['Departamento', 'Colaboradores', 'Salário médio', 'Turnover'],
    rows: [
      ['Tecnologia', '48', 'R$ 11.420', '2,1%'],
      ['Comercial', '37', 'R$ 6.980', '4,8%'],
      ['Operações', '64', 'R$ 4.150', '3,6%'],
      ['Financeiro', '19', 'R$ 8.730', '1,2%'],
      ['Pessoas', '12', 'R$ 7.310', '0,9%'],
    ],
    bar: 1,
    total: ['Total', '180', 'R$ 7.365', '2,9%'],
    time: '2,1 s',
    kpi: { label: 'Colaboradores ativos', value: '180', note: 'em 5 departamentos' },
  },
  {
    format: 'excel',
    file: 'admissoes_2026.xlsx',
    formula: '=SOMA(D2:D6)',
    prompt: 'Planilha com as admissões de 2026 por mês e tipo de contrato',
    tables: ['colaboradores', 'cargos'],
    link: ['cargo_id', 'id'],
    filters: ['admissão em 2026', 'por mês'],
    title: 'Admissões por mês',
    subtitle: 'Janeiro a maio de 2026 · RH Produção',
    cols: ['Mês', 'CLT', 'Estágio', 'Total'],
    rows: [
      ['Janeiro', '12', '3', '15'],
      ['Fevereiro', '9', '2', '11'],
      ['Março', '14', '4', '18'],
      ['Abril', '8', '1', '9'],
      ['Maio', '11', '3', '14'],
    ],
    bar: 3,
    total: ['Total', '54', '13', '67'],
    time: '1,6 s',
    kpi: { label: 'Admissões no ano', value: '67', note: '+12% sobre 2025' },
  },
  {
    format: 'pdf',
    prompt: 'Férias vencidas por gestor, com os dias acumulados',
    tables: ['ferias', 'colaboradores'],
    link: ['colaborador_id', 'matricula'],
    filters: ['vencimento < hoje', 'por gestor'],
    title: 'Férias vencidas por gestor',
    subtitle: 'Posição de hoje · RH Produção',
    cols: ['Gestor', 'Pessoas', 'Dias acumulados', 'Mais antiga'],
    rows: [
      ['Marina Costa', '6', '84', '03/2025'],
      ['Rafael Lima', '4', '52', '07/2025'],
      ['Juliana Alves', '3', '41', '05/2025'],
      ['Pedro Rocha', '2', '30', '09/2025'],
    ],
    bar: 2,
    total: ['Total', '15', '207', ''],
    time: '1,8 s',
    kpi: { label: 'Dias de férias vencidos', value: '207', note: '15 pessoas, 4 gestores' },
  },
  {
    format: 'excel',
    file: 'folha_centro_custo.xlsx',
    formula: '=SOMA(B2:B5)',
    prompt: 'Folha de setembro por centro de custo, comparada com agosto',
    tables: ['folha', 'centros_custo'],
    link: ['centro_custo_id', 'id'],
    filters: ['competência = 09/2026', 'por centro de custo'],
    title: 'Folha por centro de custo',
    subtitle: 'Setembro × agosto · Folha (Oracle)',
    cols: ['Centro de custo', 'Setembro', 'Agosto', 'Variação'],
    rows: [
      ['Administrativo', 'R$ 412.300', 'R$ 405.880', '+1,6%'],
      ['Produção', 'R$ 1.284.900', 'R$ 1.301.200', '−1,3%'],
      ['Vendas', 'R$ 538.700', 'R$ 497.100', '+8,4%'],
      ['Tecnologia', 'R$ 621.450', 'R$ 618.000', '+0,6%'],
    ],
    bar: 1,
    total: ['Total', 'R$ 2.857.350', 'R$ 2.822.180', '+1,2%'],
    time: '2,6 s',
    kpi: { label: 'Folha de setembro', value: 'R$ 2,86 mi', note: '+1,2% sobre agosto' },
  },
  {
    format: 'pdf',
    prompt: 'Horas extras por setor no 3º trimestre, com o custo',
    tables: ['ponto', 'setores'],
    link: ['setor_id', 'id'],
    filters: ['período = 3º tri/2026', 'por setor'],
    title: 'Horas extras por setor',
    subtitle: '3º trimestre de 2026 · Ponto',
    cols: ['Setor', 'Pessoas', 'Horas', 'Custo'],
    rows: [
      ['Produção', '42', '1.284', 'R$ 61.900'],
      ['Logística', '18', '512', 'R$ 22.450'],
      ['Manutenção', '11', '398', 'R$ 19.870'],
      ['Qualidade', '7', '126', 'R$ 5.940'],
    ],
    bar: 2,
    total: ['Total', '78', '2.320', 'R$ 110.160'],
    time: '2,3 s',
    kpi: { label: 'Horas extras no trimestre', value: '2.320', note: 'R$ 110 mil de custo' },
  },
  {
    format: 'excel',
    file: 'afastamentos_2026.xlsx',
    formula: '=MÉDIA(C2:C5)',
    prompt: 'Afastamentos de 2026 por motivo em Excel, com a média de dias',
    tables: ['afastamentos', 'colaboradores'],
    link: ['colaborador_id', 'matricula'],
    filters: ['início em 2026', 'por motivo'],
    title: 'Afastamentos por motivo',
    subtitle: '2026 até hoje · RH Produção',
    cols: ['Motivo', 'Casos', 'Dias', 'Média (dias)'],
    rows: [
      ['Doença', '38', '412', '10,8'],
      ['Acidente de trabalho', '6', '148', '24,7'],
      ['Licença-maternidade', '4', '480', '120,0'],
      ['Outros', '11', '57', '5,2'],
    ],
    bar: 2,
    total: ['Total', '59', '1.097', '18,6'],
    time: '1,9 s',
    kpi: { label: 'Dias afastados no ano', value: '1.097', note: '59 casos' },
  },
]

/** Campos das tabelas de exemplo (como o catálogo mostra). */
export const COLUMNS: Record<string, string[]> = {
  colaboradores: ['matricula', 'nome', 'departamento_id', 'cargo_id', 'admissao', 'situacao'],
  departamentos: ['id', 'nome', 'gestor_id', 'centro_custo'],
  ferias: ['colaborador_id', 'periodo', 'vencimento', 'dias'],
  folha: ['competencia', 'colaborador_id', 'centro_custo_id', 'valor'],
  centros_custo: ['id', 'nome', 'empresa'],
  cargos: ['id', 'descricao', 'tipo_contrato', 'nivel'],
  ponto: ['colaborador_id', 'setor_id', 'data', 'horas_extras'],
  setores: ['id', 'nome', 'gestor_id'],
  afastamentos: ['colaborador_id', 'motivo', 'inicio', 'fim', 'dias'],
}
