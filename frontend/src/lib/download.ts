/** Nome do arquivo no `Content-Disposition` (o `filename*` em UTF-8 tem preferência). */
export function attachmentName(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition)
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1])
    } catch {
      // nome malformado: tenta o simples
    }
  }
  return /filename="([^"]+)"/i.exec(disposition)?.[1] ?? fallback
}

/** Entrega um arquivo baixado pela API ao navegador (a pasta de downloads de quem pediu). */
export function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  // Depois do clique o navegador já tem o arquivo.
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
