import { ArrowUp, Check } from 'lucide-react'
import { useEffect, useRef, type CSSProperties } from 'react'

import { AiMark } from '@/features/copilot/AiMark'
import { cn } from '@/lib/utils'

import { startShowcase } from './animate'
import './showcase.css'

const bob = (d: string, dl = '0s') => ({ '--d': d, '--dl': dl }) as CSSProperties

/**
 * A área visual das telas de acesso: um pedido em português vira um relatório pronto, em planos de
 * profundidade que giram de leve com o mouse (a coreografia está em `animate.ts`).
 */
export function LoginShowcase({ className }: { className?: string }) {
  const root = useRef<HTMLElement>(null)

  useEffect(() => {
    if (!root.current) return
    return startShowcase(root.current)
  }, [])

  return (
    <section ref={root} aria-label="Como o RelatAI funciona" className={cn('ls', className)}>
      <svg className="ls-links" data-ref="links" aria-hidden>
        <path className="ls-link-glow" data-ref="link-glow" pathLength={1} />
        <path className="ls-link-line" data-ref="link-line" pathLength={1} />
        <circle className="ls-link-dot" data-ref="link-a" r={3.5} />
        <circle className="ls-link-dot" data-ref="link-b" r={3.5} />
      </svg>
      <div className="ls-scene" aria-hidden>
        <div className="ls-rig" data-ref="rig">
          <div className="ls-floor" />
          <div className="ls-sheet is-back" data-ref="sheet-a" />
          <div className="ls-sheet is-front" data-ref="sheet-b" />
          <div className="ls-n-src1">
            <div className="ls-bob" style={bob('8s')}>
              <div className="ls-card ls-src" data-ref="src1" />
            </div>
          </div>
          <div className="ls-n-src2">
            <div className="ls-bob" style={bob('9s', '-3s')}>
              <div className="ls-card ls-src" data-ref="src2" />
            </div>
          </div>
          <div className="ls-n-kpi">
            <div className="ls-bob" style={bob('7.5s', '-2s')}>
              <div className="ls-card ls-kpi is-off" data-ref="kpi">
                <p className="ls-kpi-label" data-ref="kpi-label" />
                <p className="ls-kpi-value" data-ref="kpi-value" />
                <p className="ls-kpi-note" data-ref="kpi-note" />
              </div>
            </div>
          </div>
          <div className="ls-n-prompt">
            <div className="ls-bob" style={bob('6.5s', '-1s')}>
              <div className="ls-card ls-prompt is-idle" data-ref="prompt">
                <AiMark className="size-[18px]" />
                <span className="ls-prompt-text">
                  <span data-ref="prompt-text" />
                  <span className="ls-caret" />
                </span>
                <span className="ls-send">
                  <ArrowUp className="size-4" />
                </span>
              </div>
            </div>
          </div>
          <div className="ls-n-done">
            <div className="ls-bob" style={bob('6s', '-4s')}>
              <div className="ls-card ls-done is-off" data-ref="done">
                <Check className="size-4" />
                <span data-ref="done-text" />
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
