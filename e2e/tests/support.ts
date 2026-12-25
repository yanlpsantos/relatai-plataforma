import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { inflateRawSync } from 'node:zlib'

export const USER_FILE = resolve(import.meta.dirname, '..', '.auth', 'user.json')

export interface TestUser {
  org: string
  email: string
  name: string
  password: string
}

export const testUser = (): TestUser => JSON.parse(readFileSync(USER_FILE, 'utf8')) as TestUser

/** Consulta direto no banco fictício de RH (para conferir o que a tela mostra). */
export function hrDemo(sql: string): string {
  return execFileSync(
    'docker',
    ['compose', 'exec', '-T', 'hr-demo-db', 'sh', '-c', 'psql -U "$POSTGRES_USER" -d hr_demo -Atc "$0"', sql],
    { cwd: resolve(import.meta.dirname, '..', '..'), encoding: 'utf8' },
  ).trim()
}

// --- Planilhas baixadas (.xlsx é um zip de XMLs; lido aqui sem dependências) ---------------------

function zipEntry(zip: Buffer, name: string): string | null {
  // Diretório central: no fim do arquivo (registro 0x06054b50).
  const end = zip.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]))
  let at = zip.readUInt32LE(end + 16)
  const count = zip.readUInt16LE(end + 10)
  for (let i = 0; i < count; i++) {
    const method = zip.readUInt16LE(at + 10)
    const size = zip.readUInt32LE(at + 20)
    const nameLength = zip.readUInt16LE(at + 28)
    const extra = zip.readUInt16LE(at + 30)
    const comment = zip.readUInt16LE(at + 32)
    const local = zip.readUInt32LE(at + 42)
    if (zip.toString('utf8', at + 46, at + 46 + nameLength) === name) {
      const start = local + 30 + zip.readUInt16LE(local + 26) + zip.readUInt16LE(local + 28)
      const data = zip.subarray(start, start + size)
      return (method === 8 ? inflateRawSync(data) : data).toString('utf8')
    }
    at += 46 + nameLength + extra + comment
  }
  return null
}

const unescapeXml = (text: string) =>
  text.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, '&')

export interface SheetCell {
  text: string
  /** Número de verdade (datas no Excel também são números). */
  numeric: boolean
}

/** As abas e as linhas da primeira aba de uma planilha .xlsx. */
export function readXlsx(file: Buffer): { sheets: string[]; rows: SheetCell[][] } {
  const workbook = zipEntry(file, 'xl/workbook.xml') ?? ''
  const sheets = [...workbook.matchAll(/<sheet [^>]*name="([^"]*)"/g)].map((m) => unescapeXml(m[1]))
  const shared = [...(zipEntry(file, 'xl/sharedStrings.xml') ?? '').matchAll(/<si>([\s\S]*?)<\/si>/g)].map((m) =>
    unescapeXml([...m[1].matchAll(/<t[^>]*>([\s\S]*?)<\/t>/g)].map((t) => t[1]).join('')),
  )
  const sheet = zipEntry(file, 'xl/worksheets/sheet1.xml') ?? ''
  const rows = [...sheet.matchAll(/<row[^>]*>([\s\S]*?)<\/row>/g)].map((row) =>
    [...row[1].matchAll(/<c ([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g)].map((cell): SheetCell => {
      const type = /t="(\w+)"/.exec(cell[1])?.[1]
      const body = cell[2] ?? ''
      if (type === 'inlineStr') return { text: unescapeXml(/<t[^>]*>([\s\S]*?)<\/t>/.exec(body)?.[1] ?? ''), numeric: false }
      const value = /<v>([\s\S]*?)<\/v>/.exec(body)?.[1] ?? ''
      if (type === 's') return { text: shared[Number(value)] ?? '', numeric: false }
      return { text: unescapeXml(value), numeric: type === undefined && value !== '' }
    }),
  )
  return { sheets, rows }
}
