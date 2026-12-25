/**
 * Paginação do relatório na tela: distribui os pedaços (títulos, parágrafos, linhas de tabela,
 * fichas…) em folhas do tamanho da página, pela altura medida de cada um. Nenhum pedaço é
 * cortado ao meio; o título de um grupo não fica sozinho no pé da folha; uma tabela que continua
 * na folha seguinte repete os títulos das colunas (a altura deles entra na conta).
 *
 * Relatório grande é medido em blocos: o `Paginator` recebe as alturas aos poucos e vai fechando
 * as folhas — a primeira aparece antes de o resto estar pronto.
 */

export interface PieceShape {
  /** Quebra de página forçada (bloco “quebra de página” ou ficha “uma por página”). */
  breakBefore?: boolean
  /** Linha de uma tabela (o índice da tabela): ao começar numa folha, soma o cabeçalho dela. */
  table?: number
  /** Não fica sozinho no pé da folha (título de grupo): vai junto com o pedaço seguinte. */
  keepWithNext?: boolean
}

export interface Measures {
  /** Altura de cada pedaço (px), na ordem. */
  heights: number[]
  /** Por tabela: o que ela ocupa além das linhas (títulos das colunas e espaçamento). */
  tableExtra: Record<number, number>
  /** Altura útil da folha para o conteúdo (sem margens, cabeçalho e rodapé). */
  available: number
}

export class Paginator {
  /** Folhas fechadas (não mudam mais). */
  readonly pages: number[][] = []
  /** A folha sendo preenchida. */
  private page: number[] = []
  private used = 0
  private table: number | undefined
  /** O próximo pedaço a distribuir. */
  next = 0

  constructor(
    private readonly pieces: PieceShape[],
    private readonly available: number,
  ) {}

  private turn() {
    this.pages.push(this.page)
    this.page = []
    this.used = 0
    this.table = undefined
  }

  private cost(index: number, heights: number[], tableExtra: Record<number, number>) {
    const piece = this.pieces[index]
    if (!piece) return 0
    const extra = piece.table !== undefined && piece.table !== this.table ? (tableExtra[piece.table] ?? 0) : 0
    return (heights[index] ?? 0) + extra
  }

  /** Distribui os pedaços já medidos (até `measured`, exclusive). */
  feed(measured: number, heights: number[], tableExtra: Record<number, number>): void {
    const last = measured >= this.pieces.length
    while (this.next < measured) {
      const index = this.next
      const piece = this.pieces[index]
      if (!piece) break
      const following = this.pieces[index + 1]
      const keep = piece.keepWithNext && following && !following.breakBefore && following.table === piece.table
      // Título de grupo no fim do bloco medido: espera a altura do pedaço seguinte.
      if (keep && index + 1 >= measured && !last) break
      if (piece.breakBefore && this.page.length > 0) this.turn()
      let height = this.cost(index, heights, tableExtra)
      const needed = keep ? height + (heights[index + 1] ?? 0) : height
      if (this.page.length > 0 && this.used + needed > this.available) {
        this.turn()
        height = this.cost(index, heights, tableExtra)
      }
      this.page.push(index)
      this.used += height
      this.table = piece.table
      this.next += 1
    }
  }

  /** As folhas até agora (a última ainda pode crescer, se não terminou). */
  result(): number[][] {
    return this.page.length > 0 || this.pages.length === 0 ? [...this.pages, this.page] : [...this.pages]
  }
}

/** As folhas, cada uma com os índices dos pedaços que cabem nela (sempre pelo menos uma). */
export function paginate(pieces: PieceShape[], { heights, tableExtra, available }: Measures): number[][] {
  const paginator = new Paginator(pieces, available)
  paginator.feed(pieces.length, heights, tableExtra)
  return paginator.result()
}
