import { describe, expect, it } from 'vitest'

import { attachmentName } from './download'

describe('attachmentName', () => {
  it('prefere o nome em UTF-8; sem ele, o simples; sem nada, o padrão', () => {
    expect(attachmentName(`attachment; filename="Relacao.pdf"; filename*=UTF-8''Rela%C3%A7%C3%A3o.pdf`, 'x.pdf')).toBe('Relação.pdf')
    expect(attachmentName('attachment; filename="Relacao.pdf"', 'x.pdf')).toBe('Relacao.pdf')
    expect(attachmentName(null, 'x.pdf')).toBe('x.pdf')
  })
})
