import { COLUMNS, SCENES, type Scene } from './scenes'

/*
 * A coreografia da vitrine, feita direto no DOM (é decorativa, `aria-hidden`, e muda dezenas de
 * vezes por segundo — não vale passar pelo React). `startShowcase` desenha a primeira cena pronta
 * e, se houver movimento, roda as cenas em sequência e liga a inclinação pelo mouse. Devolve a
 * função que para tudo (ao sair da tela).
 */

const TABLE_ICON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v18"/><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18M3 15h18"/></svg>'

class Stopped extends Error {}

// O mesmo ritmo do CSS (--ls-dur e --ls-move): cada passo dura meio “tempo” de animação, então as
// peças entram sempre no mesmo compasso.
const DUR = 900
const MOVE = 1200
const BEAT = DUR / 2

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className = '', text = ''): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text) node.textContent = text
  return node
}

const toNumber = (s: string) => Number(s.replace(/[^\d,]/g, '').replace(',', '.')) || 0

/**
 * A tabela do relatório, com as linhas escondidas (aparecem com a classe `is-in`). `grid`: no
 * jeito de planilha, com as letras das colunas e o número de cada linha.
 */
function buildTable(scene: Scene, grid = false): HTMLTableElement {
  const max = Math.max(...scene.rows.map((r) => toNumber(r[scene.bar] ?? '')))
  const table = el('table', grid ? 'ls-table ls-grid' : 'ls-table')
  const thead = table.createTHead()
  if (grid) {
    const letters = thead.insertRow()
    letters.className = 'ls-letters'
    letters.append(el('th'))
    scene.cols.forEach((_, i) => letters.append(el('th', '', String.fromCharCode(65 + i))))
  }
  const head = thead.insertRow()
  if (grid) head.append(el('th', 'ls-n', '1'))
  scene.cols.forEach((c, i) => head.append(el('th', i ? 'r' : '', c)))
  const cell = (row: HTMLTableRowElement, value: string, i: number, bars: boolean) => {
    const td = row.insertCell()
    if (i > 0) td.className = /^\+/.test(value) ? 'r up' : /^−/.test(value) ? 'r down' : 'r'
    if (bars && i === scene.bar) {
      td.classList.add('ls-bar-cell')
      const bar = el('i', 'ls-bar')
      bar.style.setProperty('--w', String((toNumber(value) / max) * (grid ? 0.8 : 0.62)))
      td.append(bar, el('span', '', value))
    } else td.textContent = value
  }
  const body = table.createTBody()
  scene.rows.forEach((r, n) => {
    const row = body.insertRow()
    if (grid) row.append(el('th', 'ls-n', String(n + 2)))
    r.forEach((v, i) => cell(row, v, i, true))
  })
  const foot = table.createTFoot().insertRow()
  if (grid) foot.append(el('th', 'ls-n', String(scene.rows.length + 2)))
  scene.total.forEach((v, i) => cell(foot, v, i, false))
  return table
}

/**
 * Preenche a folha: um documento (PDF: título, filtros, tabela, rodapé) ou uma planilha (Excel:
 * nome do arquivo, barra de fórmula, grade e abas). Os filtros podem chegar “voando”.
 */
function fillSheet(sheet: HTMLElement, scene: Scene, flying: boolean): HTMLTableElement {
  const chips = el('div', 'ls-chips')
  for (const f of scene.filters) chips.append(el('span', flying ? 'ls-chip is-flying' : 'ls-chip', f))
  const excel = scene.format === 'excel'
  const table = buildTable(scene, excel)
  const status = `${scene.rows.length} linhas · ${scene.time}`

  if (excel) {
    const bar = el('div', flying ? 'ls-xl-bar is-new' : 'ls-xl-bar')
    bar.append(el('i', 'ls-xl-icon', 'X'), el('b', '', scene.file ?? 'relatorio.xlsx'), el('span', 'ls-tag green', 'Excel'))
    const fx = el('div', 'ls-xl-fx')
    fx.append(el('b', '', 'fx'), el('span', '', scene.formula ?? ''))
    const tabs = el('div', 'ls-xl-tabs')
    tabs.append(el('span', 'is-on', 'Dados'), el('span', '', 'Resumo'), el('em', '', status))
    sheet.replaceChildren(bar, chips, fx, table, tabs)
    return table
  }

  const head = el('div', flying ? 'ls-head is-new' : 'ls-head')
  const titles = el('div')
  titles.append(el('h3', '', scene.title), el('p', '', scene.subtitle))
  head.append(titles, el('span', 'ls-tag red', 'PDF'))
  const foot = el('div', 'ls-foot')
  foot.append(el('span', '', 'Gerado pela IA a partir do catálogo'), el('span', '', status))
  sheet.replaceChildren(head, chips, table, foot)
  return table
}

function skeleton(sheet: HTMLElement) {
  const box = el('div', 'ls-skeleton')
  for (let i = 0; i < 10; i++) box.append(el('i'))
  sheet.replaceChildren(box)
}

function fillSource(card: HTMLElement, table: string) {
  const fields = COLUMNS[table] ?? []
  const head = el('div', 'ls-src-head')
  head.innerHTML = TABLE_ICON
  head.append(el('span', '', table), el('small', '', `${fields.length} campos`))
  const list = el('ul')
  fields.forEach((f, i) => {
    const li = el('li', '', f)
    li.dataset.field = f
    // --i: ordem de entrada (cascata); --j: ordem de saída (de baixo para cima)
    li.style.setProperty('--i', String(i))
    li.style.setProperty('--j', String(fields.length - 1 - i))
    list.append(li)
  })
  head.style.setProperty('--j', String(fields.length))
  card.classList.remove('is-on', 'is-erasing', 'is-waiting')
  card.replaceChildren(head, list)
}

/** A tabela “aguardando os dados”: só o contorno, como a folha nova antes do relatório chegar. */
function waitingSource(card: HTMLElement) {
  const head = el('div', 'ls-src-head')
  head.innerHTML = TABLE_ICON
  head.append(el('i', 'ls-ph'))
  const list = el('ul')
  ;[70, 52, 82, 60, 44].forEach((w, i) => {
    const li = el('li')
    li.append(el('i', 'ls-ph'))
    li.style.setProperty('--w', `${w}%`)
    li.style.setProperty('--i', String(i))
    list.append(li)
  })
  card.classList.remove('is-on', 'is-erasing')
  card.classList.add('is-waiting')
  card.replaceChildren(head, list)
}

export function startShowcase(root: HTMLElement): () => void {
  const ref = (name: string) => root.querySelector<HTMLElement>(`[data-ref="${name}"]`)!
  const rig = ref('rig')
  const prompt = ref('prompt')
  const promptText = ref('prompt-text')
  const kpi = ref('kpi')
  const done = ref('done')
  const sources = [ref('src1'), ref('src2')]
  const links = ref('links')
  const linkLines = [ref('link-glow'), ref('link-line')]
  const linkDots = [ref('link-a'), ref('link-b')]
  let link: { a: HTMLElement; b: HTMLElement } | null = null
  let front = ref('sheet-b')
  let back = ref('sheet-a')

  let alive = true
  const timers = new Set<number>()
  let raf = 0
  const wait = (ms: number) =>
    new Promise<void>((resolve, reject) => {
      const id = window.setTimeout(() => {
        timers.delete(id)
        if (alive) resolve()
        else reject(new Stopped())
      }, ms)
      timers.add(id)
    })
  const later = (fn: () => void, ms: number) => {
    const id = window.setTimeout(() => {
      timers.delete(id)
      if (alive) fn()
    }, ms)
    timers.add(id)
  }

  function finish(scene: Scene, animate: boolean) {
    ref('kpi-label').textContent = scene.kpi.label
    ref('kpi-note').textContent = scene.kpi.note
    ref('done-text').textContent = `${scene.format === 'excel' ? 'Planilha pronta' : 'PDF pronto'} em ${scene.time}`
    kpi.classList.remove('is-off')
    // o “pronto” entra um compasso depois do indicador
    if (animate) later(() => done.classList.remove('is-off'), BEAT)
    else done.classList.remove('is-off')
    const value = ref('kpi-value')
    const match = scene.kpi.value.match(/^(\D*)([\d.,]+)(.*)$/)
    if (!animate || !match) return void (value.textContent = scene.kpi.value)
    const [, pre = '', num = '', post = ''] = match
    const decimals = num.includes(',') ? (num.split(',')[1] ?? '').length : 0
    const target = Number(num.replace(/\./g, '').replace(',', '.'))
    const fmt = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
    const t0 = performance.now()
    const step = (now: number) => {
      if (!alive) return
      const p = Math.min(1, (now - t0) / DUR)
      value.textContent = pre + fmt.format(target * (1 - Math.pow(1 - p, 3))) + post
      if (p < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }

  // Primeira cena já pronta (é também o quadro fixo de quem prefere sem movimento).
  const first = SCENES[0]!
  fillSheet(back, SCENES[SCENES.length - 1]!, false).querySelectorAll('tr').forEach((tr) => tr.classList.add('is-in'))
  fillSheet(front, first, false).querySelectorAll('tr').forEach((tr) => tr.classList.add('is-in'))
  first.tables.forEach((t, i) => fillSource(sources[i]!, t))
  promptText.textContent = first.prompt
  finish(first, false)
  root.dataset.phase = 'done'
  // o primeiro pedido também mostra o relacionamento entre as tabelas (fica até a troca)
  showLink(first)

  const motion =
    typeof window.matchMedia === 'function' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (!motion) return () => {}

  // Inclinação pelo mouse (suavizada) e uma deriva lenta quando parado.
  let tx = 0
  let ty = 0
  let cx = 0
  let cy = 0
  const t0 = performance.now()
  const onMove = (e: PointerEvent) => {
    const r = root.getBoundingClientRect()
    tx = Math.max(-1, Math.min(1, ((e.clientX - r.left) / r.width - 0.5) * 2))
    ty = Math.max(-1, Math.min(1, ((e.clientY - r.top) / r.height - 0.5) * 2))
  }
  const onLeave = () => {
    tx = 0
    ty = 0
  }
  const fine = window.matchMedia('(pointer: fine)').matches
  if (fine) {
    root.addEventListener('pointermove', onMove)
    root.addEventListener('pointerleave', onLeave)
  }
  const frame = (now: number) => {
    cx += (tx - cx) * 0.06
    cy += (ty - cy) * 0.06
    const s = (now - t0) / 1000
    // A transformação vai direto no elemento (variáveis CSS seriam herdadas por toda a cena e
    // obrigariam o navegador a recalcular o estilo de cada peça a cada quadro).
    const rx = 10 - cy * 7 + Math.cos(s * 0.27) * 1.2
    const ry = -18 + cx * 11 + Math.sin(s * 0.33) * 2.5
    rig.style.transform = `rotateX(${rx.toFixed(3)}deg) rotateY(${ry.toFixed(3)}deg)`
    if (link) drawLink(link.a, link.b)
    raf = requestAnimationFrame(frame)
  }
  raf = requestAnimationFrame(frame)

  /**
   * O relacionamento entre as duas tabelas, como num diagrama do banco: uma curva da borda de uma
   * tabela à da outra, na altura dos campos que se ligam. As tabelas giram e flutuam em 3D, então a
   * curva é redesenhada a cada quadro (só enquanto aparece) a partir da posição delas na tela.
   */
  function drawLink(a: HTMLElement, b: HTMLElement) {
    const box = root.getBoundingClientRect()
    const ra = a.getBoundingClientRect()
    const rb = b.getBoundingClientRect()
    const ca = a.closest('.ls-src')!.getBoundingClientRect()
    const cb = b.closest('.ls-src')!.getBoundingClientRect()
    const ax = ca.left - box.left
    const ay = ra.top + ra.height / 2 - box.top
    const bx = cb.left - box.left
    const by = rb.top + rb.height / 2 - box.top
    const bend = Math.max(36, Math.abs(by - ay) * 0.45)
    const d = `M ${ax.toFixed(1)} ${ay.toFixed(1)} C ${(ax - bend).toFixed(1)} ${ay.toFixed(1)}, ${(bx - bend).toFixed(1)} ${by.toFixed(1)}, ${bx.toFixed(1)} ${by.toFixed(1)}`
    linkLines.forEach((line) => line.setAttribute('d', d))
    linkDots[0]!.setAttribute('cx', ax.toFixed(1))
    linkDots[0]!.setAttribute('cy', ay.toFixed(1))
    linkDots[1]!.setAttribute('cx', bx.toFixed(1))
    linkDots[1]!.setAttribute('cy', by.toFixed(1))
  }

  function showLink(scene: Scene) {
    const a = sources[0]!.querySelector<HTMLElement>(`li[data-field="${scene.link[0]}"]`)
    const b = sources[1]!.querySelector<HTMLElement>(`li[data-field="${scene.link[1]}"]`)
    if (!a || !b) return
    a.classList.add('is-key')
    b.classList.add('is-key')
    link = { a, b }
    drawLink(a, b)
    links.classList.add('is-on')
  }

  function hideLink() {
    links.classList.remove('is-on')
    const current = link
    current?.a.classList.remove('is-key')
    current?.b.classList.remove('is-key')
    // a curva some com o fade; só depois para de ser redesenhada
    later(() => {
      if (link === current) link = null
    }, DUR)
  }

  async function type(text: string) {
    promptText.textContent = ''
    for (const ch of text) {
      promptText.textContent += ch
      await wait(29 + Math.random() * 22 - (ch === ' ' ? 10 : 0))
    }
  }

  async function play(scene: Scene) {
    root.dataset.phase = 'type'
    prompt.classList.remove('is-idle')
    await type(scene.prompt)
    await wait(BEAT)
    prompt.classList.add('is-idle')
    root.dataset.phase = 'read'
    // As tabelas “chegam” agora: o nome e os campos entram em cascata no lugar do contorno vazio.
    for (const [i, card] of sources.entries()) {
      fillSource(card, scene.tables[i]!)
      card.classList.add('is-fresh', 'is-on')
      later(() => card.classList.remove('is-fresh'), DUR * 2)
      await wait(BEAT * 2)
    }
    showLink(scene)
    await wait(BEAT * 3)
    root.dataset.phase = 'build'
    // A apresentação do relatório é calma: título, filtros um a um, linhas uma a uma e uma pausa
    // com a folha pronta antes do indicador e do “pronto”.
    const table = fillSheet(front, scene, true)
    await wait(BEAT * 2)
    for (const chip of front.querySelectorAll('.ls-chip.is-flying')) {
      chip.classList.remove('is-flying')
      await wait(BEAT)
    }
    await wait(BEAT * 2)
    sources.forEach((card) => card.classList.remove('is-on'))
    for (const tr of table.querySelectorAll('tbody tr, tfoot tr')) {
      tr.classList.add('is-in')
      await wait(BEAT)
    }
    await wait(BEAT * 3)
    finish(scene, true)
    root.dataset.phase = 'done'
  }

  /** As tabelas se apagam (os campos somem de baixo para cima) e voltam a “aguardar os dados”. */
  function eraseSources() {
    for (const [i, card] of sources.entries()) {
      later(() => {
        card.classList.add('is-erasing')
        later(() => {
          waitingSource(card)
          card.classList.add('is-fresh')
          later(() => card.classList.remove('is-fresh'), DUR * 2)
        }, DUR)
      }, i * BEAT)
    }
  }

  /**
   * Fim do pedido: o relacionamento se recolhe, as tabelas se apagam e ficam aguardando os dados;
   * a folha pronta recua para a pilha e uma nova (em branco) vem da frente.
   */
  async function swap() {
    root.dataset.phase = 'idle'
    hideLink()
    kpi.classList.add('is-off')
    done.classList.add('is-off')
    promptText.textContent = ''
    await wait(DUR)
    eraseSources()
    back.className = 'ls-sheet is-gone'
    front.className = 'ls-sheet is-back'
    await wait(MOVE)
    back.className = 'ls-sheet is-enter is-instant'
    skeleton(back)
    void back.offsetWidth
    back.className = 'ls-sheet is-front'
    ;[front, back] = [back, front]
    await wait(MOVE)
  }

  ;(async () => {
    await wait(5000)
    for (let i = 1; ; i++) {
      const next = SCENES[i % SCENES.length]!
      await swap()
      await play(next)
      await wait(4600)
    }
  })().catch((error: unknown) => {
    if (!(error instanceof Stopped)) throw error
  })

  return () => {
    alive = false
    timers.forEach((id) => window.clearTimeout(id))
    cancelAnimationFrame(raf)
    root.removeEventListener('pointermove', onMove)
    root.removeEventListener('pointerleave', onLeave)
  }
}
