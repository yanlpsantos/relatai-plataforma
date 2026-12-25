import { randomBytes } from 'node:crypto'

import { expect, test, type Page } from '@playwright/test'

import { testUser } from './support'

const MAILPIT = `http://localhost:${process.env.MAILPIT_UI_PORT ?? '8025'}`
const SHOTS = process.env.E2E_SCREENSHOTS

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
}

/** O link do convite, lido no Mailpit (a caixa local que captura os e-mails). */
async function invitationLink(email: string): Promise<string> {
  for (let attempt = 0; attempt < 20; attempt++) {
    const found = (await (await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:${email}`)}`)).json()) as {
      messages: { ID: string }[]
    }
    if (found.messages.length > 0) {
      const message = (await (await fetch(`${MAILPIT}/api/v1/message/${found.messages[0]!.ID}`)).json()) as { Text: string }
      const link = message.Text.match(/https?:\/\/\S+\/convite#token=[\w-]+/)?.[0]
      if (link) return link
    }
    await new Promise((done) => setTimeout(done, 500))
  }
  throw new Error('e-mail de convite não chegou')
}

test('convidar, aceitar, trocar papel e desativar', async ({ page, browser }) => {
  const admin = testUser()
  const stamp = Date.now()
  const guest = { name: 'Pessoa Convidada', email: `convite-${stamp}@example.com`, password: randomBytes(18).toString('base64url') }

  await test.step('1. O administrador convida', async () => {
    await page.goto('/login')
    await page.getByLabel('E-mail').fill(admin.email)
    await page.getByRole('textbox', { name: 'Senha' }).fill(admin.password)
    await page.getByRole('button', { name: 'Entrar' }).click()
    await page.getByRole('link', { name: 'Usuários' }).click()
    await expect(page.getByRole('heading', { name: 'Usuários' })).toBeVisible()
    await page.getByRole('button', { name: 'Convidar pessoa' }).click()
    const dialog = page.getByRole('dialog', { name: 'Convidar pessoa' })
    await dialog.getByLabel('Nome').fill(guest.name)
    await dialog.getByLabel('E-mail').fill(guest.email)
    await expect(dialog.getByLabel('Papel')).toHaveValue('viewer')
    await shot(page, '1-convidar')
    await dialog.getByRole('button', { name: 'Enviar convite' }).click()
    await expect(page.getByText(`Convite enviado para ${guest.email}.`)).toBeVisible()
    const row = page.getByRole('table', { name: 'Pessoas' }).getByRole('row').filter({ hasText: guest.email })
    await expect(row).toContainText('Convite enviado')
    await expect(row).toContainText('Visualizador')
    await shot(page, '2-lista')
  })

  await test.step('2. A pessoa aceita o convite e entra', async () => {
    const link = new URL(await invitationLink(guest.email))
    const context = await browser.newContext()
    const guestPage = await context.newPage()
    await guestPage.goto(`${link.pathname}${link.hash}`)
    await expect(guestPage.getByRole('heading', { name: 'Boas-vindas, Pessoa' })).toBeVisible()
    await expect(guestPage.getByText(admin.org)).toBeVisible()
    await shot(guestPage, '3-aceitar')
    await guestPage.getByLabel('Senha', { exact: true }).fill(guest.password)
    await guestPage.getByLabel('Confirme a senha').fill(guest.password)
    await guestPage.getByRole('button', { name: 'Criar senha' }).click()
    await expect(guestPage.getByText('Senha criada.')).toBeVisible()
    await guestPage.getByRole('textbox', { name: 'Senha' }).fill(guest.password)
    await guestPage.getByRole('button', { name: 'Entrar' }).click()
    // Visualizador: vê os relatórios, mas não as configurações da empresa nem os usuários.
    await expect(guestPage.getByRole('link', { name: 'Início', exact: true })).toBeVisible()
    await expect(guestPage.getByRole('link', { name: 'Usuários' })).toHaveCount(0)
    await context.close()
  })

  await test.step('3. O administrador troca o papel e desativa', async () => {
    await page.reload()
    const row = page.getByRole('table', { name: 'Pessoas' }).getByRole('row').filter({ hasText: guest.email })
    await expect(row).toContainText('Ativo')
    await row.getByRole('button', { name: `Ações de ${guest.name}` }).click()
    await page.getByRole('menuitem', { name: 'Trocar papel…' }).click()
    const dialog = page.getByRole('dialog', { name: 'Trocar papel' })
    await dialog.getByLabel(/Analista/).check()
    await shot(page, '4-papel')
    await dialog.getByRole('button', { name: 'Salvar' }).click()
    await expect(page.getByText(`${guest.name} agora é Analista.`)).toBeVisible()

    await row.getByRole('button', { name: `Ações de ${guest.name}` }).click()
    await page.getByRole('menuitem', { name: 'Desativar' }).click()
    await page.getByRole('dialog', { name: 'Desativar pessoa?' }).getByRole('button', { name: 'Desativar' }).click()
    await expect(row).toContainText('Desativado')
    await shot(page, '5-desativado')
  })
})
