import { execFileSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdirSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { USER_FILE, type TestUser } from './tests/support'

/**
 * Uma organização nova por execução, com um administrador de teste (e-mail já confirmado),
 * criada pelo comando `create-admin` do backend. A senha é gerada aqui, passa por variável de
 * ambiente (não aparece na linha de comando) e fica só em `.auth/` (fora do git).
 */
export default function globalSetup() {
  const stamp = new Date().toISOString().replace(/\D/g, '').slice(0, 14)
  const user: TestUser = {
    org: `E2E ${stamp}`,
    email: `e2e-${stamp}@example.com`,
    name: 'Teste E2E',
    password: randomBytes(18).toString('base64url'),
  }
  execFileSync(
    'docker',
    ['compose', 'exec', '-T', '-e', 'RELATAI_ADMIN_PASSWORD', 'backend', 'python', '-m', 'app.cli', 'create-admin',
      '--org', user.org, '--email', user.email, '--name', user.name],
    { cwd: resolve(import.meta.dirname, '..'), env: { ...process.env, RELATAI_ADMIN_PASSWORD: user.password }, stdio: 'pipe' },
  )
  mkdirSync(resolve(import.meta.dirname, '.auth'), { recursive: true })
  writeFileSync(USER_FILE, JSON.stringify(user), { mode: 0o600 })
}
