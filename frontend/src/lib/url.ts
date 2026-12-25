/**
 * Lê o token do fragmento da URL (`#token=...`) e o remove da barra de endereços, para que não
 * fique no histórico nem seja copiado junto com o link.
 */
export function takeTokenFromHash(): string | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const token = params.get('token')
  if (token) {
    window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
  }
  return token
}
