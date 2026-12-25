import { readFileSync } from 'node:fs'

import { expect, test, type Page } from '@playwright/test'

import { hrDemo, readXlsx, testUser } from './support'

const REPORT = 'Admitidos desde 2025 (E2E)'
const COLUMNS = ['Nome completo', 'Data de admissão', 'Nome do departamento']

/**
 * O relatório aparece uma folha por vez (“‹ 1/7 ›”): percorre todas pelas setas, conferindo os
 * títulos das colunas em cada uma, e devolve quantas folhas e quantas linhas de dados há.
 */
async function walkSheets(page: Page): Promise<{ sheets: number; rows: number }> {
  const report = page.getByRole('article', { name: 'Relatório' })
  const sheet = report.getByRole('region')
  await expect(sheet).toBeVisible({ timeout: 60_000 })
  const total = Number(/de (\d+)$/.exec((await sheet.getAttribute('aria-label')) ?? '')?.[1])
  const next = page.getByRole('navigation', { name: 'Folhas do relatório' }).getByRole('button', { name: 'Próxima folha' })
  let rows = 0
  for (let number = 1; number <= total; number++) {
    await expect(sheet).toHaveAttribute('aria-label', `Página ${number} de ${total}`)
    await expect(sheet.getByRole('columnheader')).toHaveText(COLUMNS)
    rows += await sheet.locator('tbody tr').count()
    if (number < total) await next.click()
  }
  if (total > 1) await expect(next).toBeDisabled()
  return { sheets: total, rows }
}

test('caminho completo: entrar, conectar o banco, montar, filtrar, ver, salvar, abrir de novo e baixar', async ({ page }) => {
  const user = testUser()
  // O relatório montado aqui está sempre certo: a conferência ao vivo não pode apontar pendência.
  const falseAlarms: string[] = []
  page.on('response', async (response) => {
    if (!response.url().endsWith('/reports/validate')) return
    const body = (await response.json()) as { errors: { path: string; message: string }[] }
    falseAlarms.push(...body.errors.map((e) => `${e.path}: ${e.message}`))
  })

  await test.step('1. Entrar', async () => {
    await page.goto('/login')
    await page.getByLabel('E-mail').fill(user.email)
    await page.getByRole('textbox', { name: 'Senha' }).fill(user.password)
    await page.getByRole('button', { name: 'Entrar' }).click()
    // O início cumprimenta quem entrou pelo primeiro nome; a conta (no topo) leva o nome inteiro.
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(/^(Bom dia|Boa tarde|Boa noite), Teste$/)
    const account = page.getByRole('banner').getByRole('link', { name: 'Minha conta' })
    await expect(account).toHaveAttribute('title', user.name)
    // E em “Minha conta”: a organização de quem entrou.
    await account.click()
    await expect(page.getByText(user.org, { exact: true })).toBeVisible()
  })

  const menu = page.getByRole('complementary', { name: 'Menu lateral' })

  await test.step('2. Conectar o banco de RH', async () => {
    // Em “Configurações”, no menu.
    await menu.getByRole('button', { name: 'Banco de dados', exact: true }).click()
    await menu.getByRole('link', { name: 'Conectar banco de dados' }).click()
    const postgres = page.getByRole('radio', { name: /PostgreSQL/ })
    await page.locator('label').filter({ has: postgres }).click()
    await expect(postgres).toBeChecked()
    await page.getByLabel('Nome', { exact: true }).fill('RH (teste E2E)')
    await page.getByLabel('Endereço do servidor').fill('hr-demo-db')
    await page.getByLabel('Porta').fill('5432')
    await page.getByLabel('Nome do banco de dados').fill('hr_demo')
    await page.getByLabel('Usuário').fill('relatai_reader')
    const readerPassword = process.env.HR_DEMO_READER_PASSWORD
    if (!readerPassword) throw new Error('Defina HR_DEMO_READER_PASSWORD no .env (veja .env.example).')
    await page.getByRole('textbox', { name: 'Senha' }).fill(readerPassword)
    await page.getByRole('button', { name: 'Testar conexão' }).click()
    await expect(page.getByText('Conexão funcionando!')).toBeVisible({ timeout: 60_000 })
    await expect(page.getByText('Usuário somente leitura — ótimo.')).toBeVisible()
    await page.getByRole('button', { name: 'Salvar conexão' }).click()
    await expect(page.getByText('Conexão “RH (teste E2E)” salva e funcionando.')).toBeVisible()
  })

  await test.step('3. Ver as tabelas e os campos', async () => {
    await page.getByRole('link', { name: 'Descobrir tabelas' }).click()
    // Com a massa pesada opcional (make demo-pesado) há também a área “folha”: aqui, só “hr”.
    await expect(page.getByRole('heading', { name: 'Descobrir tabelas' })).toBeVisible()
    await expect(page.getByText(/Vamos ler a área hr|Em quais áreas/)).toBeVisible()
    const heavy = page.getByRole('checkbox', { name: /^folha/ })
    if (await heavy.count()) {
      await page.locator('label').filter({ has: heavy }).click()
      await expect(heavy).not.toBeChecked()
      await expect(page.getByRole('checkbox', { name: /^hr/ })).toBeChecked()
    } else {
      await expect(page.getByText('Vamos ler a área hr (4 tabelas).')).toBeVisible()
    }
    await page.getByRole('button', { name: 'Descobrir tabelas' }).click()
    // Lida a estrutura, a tela passa às tabelas do banco: 4 tabelas, 32 campos ao todo.
    await expect(page.getByRole('heading', { name: 'Tabelas de RH (teste E2E)', level: 1 })).toBeVisible({ timeout: 60_000 })
    const tables = page.getByRole('main').getByRole('list').getByRole('listitem')
    await expect(tables).toHaveCount(4)
    const fieldCounts = await tables
      .getByRole('link')
      .evaluateAll((links) => links.map((link) => Number(/(\d+) campos?$/.exec(link.textContent?.trim() ?? '')?.[1])))
    expect(fieldCounts.reduce((total, count) => total + count, 0)).toBe(32)
    await page.getByText('Colaboradores', { exact: true }).click()
    await expect(page.getByText('Nome completo').first()).toBeVisible()
    await expect(page.getByText('Data de admissão').first()).toBeVisible()
  })

  await test.step('4–5. Criar o relatório (em Colaborador › Documentos), abrir o editor e escolher a tabela base', async () => {
    // “Relatórios” no menu abre as categorias (a lista sugerida de RH, criada com a organização).
    await menu.getByRole('button', { name: 'Relatórios', exact: true }).click()
    await expect(menu.getByRole('button', { name: 'Folha de pagamento' })).toBeVisible()
    // Criado de dentro da subcategoria (Colaborador › Documentos): é lá que ele nasce.
    // “Colaborador” tem subcategorias: no menu, ele só abre e fecha (não tem tela).
    await menu.getByRole('button', { name: 'Colaborador', exact: true }).click()
    await menu.getByRole('link', { name: 'Documentos', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Documentos', level: 1 })).toBeVisible()
    await page.getByRole('link', { name: 'Novo relatório' }).click()
    // A pasta onde ele será criado, logo abaixo do título.
    await expect(page.getByRole('heading', { name: 'Novo relatório', level: 1 })).toBeVisible()
    await expect(page.getByRole('main').getByText('Colaborador › Documentos', { exact: true })).toBeVisible()
    // Organização nova: o primeiro código livre é o 001.
    await expect(page.getByRole('textbox', { name: 'Código' })).toHaveValue('001')
    await page.getByLabel('Nome do relatório').fill(REPORT)
    await page.getByRole('button', { name: 'Abrir o editor' }).click()
    await expect(page.getByRole('article', { name: 'Folha do relatório' })).toBeVisible()
    // A tabela base se escolhe nas propriedades do relatório, com busca.
    await page.getByRole('complementary', { name: 'Propriedades' }).getByRole('button', { name: 'Escolher a tabela base' }).click()
    const picker = page.getByRole('dialog', { name: 'Tabela base' })
    await picker.getByRole('searchbox', { name: 'Buscar tabela' }).fill('colab')
    // Nome no banco em destaque e a descrição ao lado.
    await picker.getByRole('button', { name: 'employees Colaboradores' }).click()
    await expect(page.getByText('Tabela base: “Colaboradores”. Cada linha do relatório é um registro dela.')).toBeVisible()
  })

  const sheet = page.getByRole('article', { name: 'Folha do relatório' })
  const fields = page.getByRole('complementary', { name: 'Campos disponíveis' })
  const headers = () => sheet.getByRole('button', { name: /^Coluna / }).evaluateAll((cells) => cells.map((c) => c.getAttribute('aria-label')))

  await test.step('6. Arrastar campos para a tabela', async () => {
    // Arrasto de verdade, com o mouse: pega o campo e solta na área da tabela.
    const source = fields.getByRole('button', { name: /^Nome completo\. Arraste/ })
    const target = sheet.getByText('Arraste campos para cá')
    const from = await source.boundingBox()
    const to = await target.boundingBox()
    if (!from || !to) throw new Error('campo ou tabela fora da tela')
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2)
    await page.mouse.down()
    await page.mouse.move(from.x + from.width / 2 + 20, from.y + from.height / 2, { steps: 5 })
    await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 20 })
    await page.mouse.up()
    await expect.poll(headers).toEqual(['Coluna Nome completo'])

    // Também pelo “+” (a alternativa ao arrastar), inclusive um campo de uma tabela ligada.
    await fields.getByRole('button', { name: 'Incluir “Data de admissão” na tabela' }).click()
    await fields.getByRole('button', { name: /^Departamentos/ }).click()
    await fields.getByRole('button', { name: 'Incluir “Nome do departamento” na tabela' }).click()
    await expect.poll(headers).toEqual(['Coluna Nome completo', 'Coluna Data de admissão', 'Coluna Nome do departamento'])
  })

  // A condição fixa “Data de admissão é a partir de 01/01/2025”, conferida na janela de filtros.
  const checkFilter = async () => {
    await page.getByRole('button', { name: /^Filtros/ }).click()
    const filters = page.getByRole('dialog', { name: 'Filtros' })
    await filters.getByRole('tab', { name: /Condições fixas/ }).click()
    const condition = filters.getByRole('listitem', { name: 'Condição: Data de admissão' })
    await expect(condition.getByRole('combobox', { name: 'Como comparar Data de admissão' })).toHaveValue('greater_or_equal')
    await expect(condition.getByRole('textbox', { name: 'Valor de Data de admissão' })).toHaveValue('01/01/2025')
    await filters.getByRole('button', { name: 'Concluir' }).click()
    await expect(page.getByRole('button', { name: /^Filtros/ })).toContainText('1')
  }

  await test.step('7. Criar um filtro', async () => {
    await page.getByRole('button', { name: /^Filtros/ }).click()
    const filters = page.getByRole('dialog', { name: 'Filtros' })
    // Duas partes: parâmetros de entrada (perguntados ao gerar) e condições fixas.
    await filters.getByRole('tab', { name: /Condições fixas/ }).click()
    await filters.getByRole('button', { name: 'Condição' }).click()
    await page.getByRole('button', { name: 'Escolher “Data de admissão”' }).click()
    const condition = filters.getByRole('listitem', { name: 'Condição: Data de admissão' })
    await condition.getByRole('combobox', { name: 'Como comparar Data de admissão' }).selectOption({ label: 'é a partir de' })
    await condition.getByRole('textbox', { name: 'Valor de Data de admissão' }).fill('01/01/2025')
    await filters.getByRole('button', { name: 'Concluir' }).click()
    await checkFilter()
  })

  // Conferido direto no banco fictício: colaboradores admitidos a partir de 2025.
  const expected = Number(hrDemo("select count(*) from hr.employees where admission_date >= date '2025-01-01'"))
  const counted = `${expected.toLocaleString('pt-BR')} registros`

  await test.step('8 e 11. Tabela repetitiva com os dados de verdade', async () => {
    await page.getByRole('button', { name: 'Pré-visualizar' }).click()
    const report = page.getByRole('article', { name: 'Relatório' })
    await expect(report.getByRole('region', { name: /^Página 1 de/ })).toBeVisible({ timeout: 60_000 })
    const first = await report.locator('tbody tr').first().locator('td').nth(1).innerText()
    expect(first).toMatch(/^\d{2}\/\d{2}\/202[5-9]$/)
    // Folhas do tamanho da página, uma por vez: uma linha da tabela para cada registro, somando
    // todas as folhas; cada folha repete os títulos das colunas. A folha vem limpa (sem “N
    // registros” nem outros avisos do sistema).
    expect(await walkSheets(page)).toMatchObject({ rows: expected })
    await expect(report.getByText(counted)).toHaveCount(0)
  })

  let reportUrl = ''
  await test.step('14. Salvar o modelo', async () => {
    // Salvar é direto (sem janela): cada salvamento vira uma versão.
    await page.getByRole('button', { name: 'Salvar' }).click()
    await expect(page.getByText(`“${REPORT}” foi salvo.`)).toBeVisible()
    await expect(page.getByRole('status').filter({ hasText: 'Tudo salvo' })).toBeVisible()
    await expect(page).toHaveURL(/\/relatorios\/[0-9a-f-]+\/editar$/)
    reportUrl = page.url().replace(/\/editar$/, '')
  })

  await test.step('15. Abrir novamente', async () => {
    // “Sair do editor” volta para a pasta do relatório (Colaborador › Documentos).
    await page.getByRole('link', { name: 'Sair do editor' }).click()
    await expect(page.getByRole('heading', { name: 'Documentos', level: 1 })).toBeVisible()
    // Na tabela da pasta: o código numa coluna e o nome (que abre o relatório) na outra.
    const listed = page.getByRole('table', { name: 'Relatórios' }).getByRole('row').filter({ hasText: REPORT })
    await expect(listed.getByRole('cell').first()).toHaveText('001')
    await listed.getByRole('link', { name: REPORT, exact: true }).click()
    await expect(page).toHaveURL(reportUrl)
    // Sem perguntas, roda ao abrir — os mesmos registros.
    expect(await walkSheets(page)).toMatchObject({ rows: expected })

    // A tela do relatório destaca só o relatório: sem nome, “Editar” ou “Histórico”.
    await expect(page.getByRole('link', { name: 'Editar' })).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'Histórico' })).toHaveCount(0)

    // A folha inteira cabe na tela: a página não rola.
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight)).toBe(true)

    // E no editor (pelas ações do relatório, na lista da pasta) volta tudo como foi salvo.
    await page.getByRole('link', { name: 'Voltar aos relatórios' }).click()
    await expect(page.getByRole('heading', { name: 'Documentos', level: 1 })).toBeVisible()
    await page.getByRole('button', { name: `Ações de “${REPORT}”` }).click()
    await page.getByRole('menuitem', { name: 'Editar' }).click()
    await expect.poll(headers).toEqual(['Coluna Nome completo', 'Coluna Data de admissão', 'Coluna Nome do departamento'])
    await checkFilter()
    await expect(page.getByRole('status').filter({ hasText: 'Tudo salvo' })).toBeVisible()
  })

  await test.step('16. Baixar o PDF e o Excel', async () => {
    await page.goto(reportUrl)
    await expect(page.getByRole('article', { name: 'Relatório' }).getByRole('region')).toBeVisible({ timeout: 60_000 })

    // “Exportar” (na barra de cima) abre as opções; cada uma baixa o arquivo.
    const exportAs = async (option: RegExp) => {
      await page.getByRole('toolbar', { name: 'Relatório pronto' }).getByRole('button', { name: 'Exportar' }).click()
      const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: option }).click()])
      return file
    }
    await expect(page.getByRole('button', { name: 'Arquivar' })).toHaveCount(0)
    const pdf = await exportAs(/^PDF/)
    expect(pdf.suggestedFilename()).toBe(`001 ${REPORT}.pdf`)
    const pdfFile = readFileSync(await pdf.path())
    expect(pdfFile.subarray(0, 5).toString('latin1')).toBe('%PDF-')

    const excel = await exportAs(/^Excel/)
    expect(excel.suggestedFilename()).toBe(`001 ${REPORT}.xlsx`)
    const { sheets, rows } = readXlsx(readFileSync(await excel.path()))
    // Uma aba só: os nomes das colunas e um registro por linha — os mesmos do banco.
    expect(sheets).toEqual([`001 ${REPORT}`.slice(0, 31)])
    expect(rows[0].map((cell) => cell.text)).toEqual(['Nome completo', 'Data de admissão', 'Nome do departamento'])
    expect(rows).toHaveLength(expected + 1)
    // A admissão vai como data de verdade (número de série do Excel), a partir de 01/01/2025.
    const firstOf2025 = 45658
    for (const row of rows.slice(1)) {
      expect(row[1].numeric).toBe(true)
      expect(Number(row[1].text)).toBeGreaterThanOrEqual(firstOf2025)
    }
    // Nada foi cortado: não há aviso de limite.
    await expect(page.getByText(/registros \(o limite do/)).toHaveCount(0)
  })

  expect(falseAlarms).toEqual([])
})
