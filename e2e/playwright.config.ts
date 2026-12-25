import { existsSync } from 'node:fs'
import { resolve } from 'node:path'

import { defineConfig, devices } from '@playwright/test'

// As senhas de teste (banco fictício de RH) vêm do .env do projeto, como no resto do ambiente.
const envFile = resolve(import.meta.dirname, '..', '.env')
if (existsSync(envFile)) process.loadEnvFile(envFile)

const port = process.env.RELATAI_WEB_PORT ?? '5173'

// Os navegadores de quem usa: Chrome (chromium), Safari (webkit) e Edge (edge, só onde o Edge
// está instalado — Windows, ou o Mac com o Edge). Padrão: só o chromium. Os três:
// E2E_BROWSERS=chromium,webkit,edge (o webkit pede `npx playwright install webkit` uma vez).
const BROWSER_DEVICES = {
  chromium: devices['Desktop Chrome'],
  webkit: devices['Desktop Safari'],
  edge: { ...devices['Desktop Edge'], channel: 'msedge' },
} as const
type Browser = keyof typeof BROWSER_DEVICES
const BROWSERS = (process.env.E2E_BROWSERS ?? 'chromium')
  .split(',')
  .map((name) => name.trim())
  .filter((name): name is Browser => name in BROWSER_DEVICES)

/**
 * Testes de ponta a ponta contra o ambiente de desenvolvimento no ar (`make up`): o navegador
 * usa a tela de verdade, a API de verdade e o banco fictício de RH. Cada execução cria uma
 * organização nova (ver global-setup.ts), então os testes não dependem de dados anteriores.
 */
export default defineConfig({
  testDir: './tests',
  globalSetup: './global-setup.ts',
  timeout: 180_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: `http://localhost:${port}`,
    // O editor é só para computador (a partir de ~1.024 px).
    viewport: { width: 1440, height: 900 },
    locale: 'pt-BR',
    timezoneId: 'America/Sao_Paulo',
    actionTimeout: 15_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: BROWSERS.map((name) => ({ name, use: { ...BROWSER_DEVICES[name], viewport: { width: 1440, height: 900 } } })),
})
