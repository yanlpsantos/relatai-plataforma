import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'

import { expect, test } from '@playwright/test'

import { testUser } from './support'

const SHOTS = process.env.E2E_SCREENSHOTS
const MAILPIT = `http://localhost:${process.env.MAILPIT_UI_PORT ?? '8025'}`
// O relatório criado no caminho completo (report-flow.spec.ts), que roda antes, na mesma empresa.
const REPORT = 'Admitidos desde 2025 (E2E)'

/** SQL no banco interno do RelatAI (adiantar o relógio do agendamento, sem esperar o horário). */
function internalDb(sql: string): string {
  return execFileSync(
    'docker',
    ['compose', 'exec', '-T', 'db', 'sh', '-c', 'psql -U "$POSTGRES_USER" -d relatai -Atc "$0"', sql],
    { cwd: resolve(import.meta.dirname, '..', '..'), encoding: 'utf8' },
  ).trim()
}

test('Agendamentos: criar, o robô roda e envia no horário, histórico, pausar e excluir', async ({ page }) => {
  const admin = testUser()
  await page.goto('/login')
  await page.getByLabel('E-mail').fill(admin.email)
  await page.getByRole('textbox', { name: 'Senha' }).fill(admin.password)
  await page.getByRole('button', { name: 'Entrar' }).click()
  // O robô (container `worker`) precisa estar no ar com `make up`. A tela só avisa quando ele está
  // desligado: confere a resposta que a tela recebeu e que o aviso não apareceu.
  const robot = page.waitForResponse((response) => response.url().endsWith('/jobs/status'))
  await page.getByRole('link', { name: 'Agendamentos' }).click()
  await expect(page.getByRole('heading', { name: 'Agendamentos' })).toBeVisible()
  expect(await (await robot).json()).toMatchObject({ online: true })
  await expect(page.getByText('Robô de envios desligado.')).toHaveCount(0)

  await test.step('1. Criar', async () => {
    await page.getByRole('button', { name: 'Novo agendamento' }).click()
    const picker = page.getByRole('combobox', { name: 'Relatório', exact: true })
    const option = picker.getByRole('option', { name: new RegExp(REPORT.replace(/[()]/g, '\\$&')) })
    await picker.selectOption({ value: (await option.first().getAttribute('value')) ?? '' })
    await page.getByText('Todo dia', { exact: true }).click()
    await page.getByLabel('Horário').fill('06:15')
    await expect(page.getByText(/Todo dia às 06:15\. Próximos:/)).toBeVisible()
    await page.getByLabel('Excel').check()
    // O e-mail já vem com quem está criando e um texto pronto; o assunto ganha um campo automático.
    await expect(page.getByLabel('Para')).toHaveValue(admin.email)
    await page.getByLabel('Assunto').fill(`${REPORT} — `)
    await page.getByRole('button', { name: '{data}' }).click()
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/agendamento-novo.png`, fullPage: true })
    await page.getByRole('button', { name: 'Criar agendamento' }).click()
    await expect(page.getByText(/Agendamento criado: .*todo dia às 06:15/)).toBeVisible()
  })

  const row = page.getByRole('table', { name: 'Agendamentos' }).getByRole('row').filter({ hasText: REPORT })
  // Colunas: relatório (e o último envio), quando, formato, próximo envio e o liga/desliga.
  const next = row.getByRole('cell').nth(3)

  await test.step('2. Chegou a hora: o robô roda sozinho', async () => {
    await expect(row.getByRole('cell').nth(1)).toHaveText('Todo dia às 06:15')
    await expect(row.getByRole('cell').nth(2)).toContainText('Excel')
    await expect(next).toHaveText(/^\S+ \d{2}\/\d{2} às 06:15$/)
    const id = internalDb(
      `SELECT s.id FROM report_schedules s JOIN reports r ON r.id = s.report_id WHERE r.name = '${REPORT}' ORDER BY s.created_at DESC LIMIT 1`,
    )
    internalDb(`UPDATE report_schedules SET next_run_at = now() - interval '1 minute' WHERE id = '${id}'`)
    await expect(async () => {
      await page.reload()
      await expect(row).toContainText('Último: enviado', { timeout: 2000 })
    }).toPass({ timeout: 60_000 })
    // O e-mail chegou (Mailpit), com o PDF e o Excel anexados.
    const found = (await (await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:${admin.email}`)}`)).json()) as {
      messages: { ID: string; Subject: string }[]
    }
    const message = found.messages.find((m) => m.Subject.startsWith(`${REPORT} — `))
    expect(message).toBeDefined()
    const full = (await (await fetch(`${MAILPIT}/api/v1/message/${message!.ID}`)).json()) as {
      Attachments: { FileName: string }[]
      Text: string
    }
    expect(full.Attachments.map((a) => a.FileName.split('.').pop()).sort()).toEqual(['pdf', 'xlsx'])
    expect(full.Text).toContain(`Segue em anexo o relatório “${REPORT}”`)
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/agendamentos-lista.png`, fullPage: true })
  })

  await test.step('3. Histórico e “Enviar agora”', async () => {
    await row.getByRole('button', { name: /Ações do agendamento/ }).click()
    await page.getByRole('menuitem', { name: 'Editar' }).click()
    const history = page.getByRole('list', { name: 'Histórico de envios' })
    await expect(history.getByRole('listitem')).toHaveCount(1)
    await page.getByRole('button', { name: 'Enviar agora' }).click()
    await expect(history.getByRole('listitem')).toHaveCount(2)
    await expect(history.getByRole('listitem').first()).toContainText('Enviado para 1 pessoa', { timeout: 60_000 })
    await expect(history.getByRole('listitem').first()).toContainText('enviado na hora')
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/agendamento-historico.png`, fullPage: true })
    await page.getByRole('link', { name: 'Agendamentos' }).first().click()
  })

  await test.step('4. Pausar e excluir', async () => {
    // Pausar é o interruptor “Ligado” da linha.
    const active = row.getByRole('switch', { name: `Ligar ou pausar o envio de ${REPORT}` })
    await expect(active).toBeChecked()
    await active.click()
    await expect(page.getByText('Agendamento pausado: nada roda até ele ser retomado.')).toBeVisible()
    await expect(active).not.toBeChecked()
    await expect(next).toHaveText('Pausado')
    await row.getByRole('button', { name: /Ações do agendamento/ }).click()
    await page.getByRole('menuitem', { name: 'Excluir' }).click()
    await page.getByRole('dialog', { name: 'Excluir agendamento?' }).getByRole('button', { name: 'Excluir' }).click()
    await expect(page.getByText(/Agendamento de “.*” excluído\./)).toBeVisible()
    await expect(row).toHaveCount(0)
  })
})
