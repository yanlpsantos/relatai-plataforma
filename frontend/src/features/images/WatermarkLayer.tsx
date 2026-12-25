import { useImageUrl } from './api'

export interface WatermarkSpec {
  image_id: string
  opacity_pct: number
  width_pct: number
}

/**
 * Marca d’água da folha: a imagem clarinha no centro da área útil, atrás do conteúdo (como no
 * PDF). A folha precisa de `relative isolate` para a camada ficar entre o fundo e o conteúdo.
 */
export function WatermarkLayer({ mark, margins }: { mark: WatermarkSpec; margins: string }) {
  const url = useImageUrl(mark.image_id)
  if (!url.data) return null
  return (
    <div data-watermark aria-hidden className="pointer-events-none absolute -z-10 flex items-center justify-center" style={{ inset: margins }}>
      <img src={url.data} alt="" className="block h-auto" style={{ width: `${mark.width_pct}%`, opacity: mark.opacity_pct / 100 }} />
    </div>
  )
}
