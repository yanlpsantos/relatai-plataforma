import { cn } from '@/lib/utils'

// Arquivos oficiais da marca em public/brand/ (não editar; derivar quando precisar).
const LOGOS = {
  full: { src: '/brand/relatai-logo.svg', width: 183, height: 32 },
  fullOnDark: { src: '/brand/relatai-logo-dark.svg', width: 183, height: 32 },
  icon: { src: '/brand/relatai-icon.svg', width: 48, height: 48 },
} as const

export function Logo({
  variant = 'full',
  className,
  decorative = false,
}: {
  variant?: keyof typeof LOGOS
  className?: string
  /** Use quando o nome já está escrito ao lado (evita leitura duplicada no leitor de tela). */
  decorative?: boolean
}) {
  const { src, width, height } = LOGOS[variant]
  if (variant === 'full') {
    // Claro e escuro: as duas versões oficiais, uma de cada vez (classe `dark` no <html>).
    const base = cn('h-8 w-auto select-none', className)
    return (
      <span role={decorative ? undefined : 'img'} aria-label={decorative ? undefined : 'RelatAI'} className="inline-flex">
        <img src={src} width={width} height={height} alt="" className={cn(base, 'dark:hidden')} draggable={false} />
        <img
          src={LOGOS.fullOnDark.src}
          width={width}
          height={height}
          alt=""
          className={cn(base, 'hidden dark:block')}
          draggable={false}
        />
      </span>
    )
  }
  return (
    <img
      src={src}
      width={width}
      height={height}
      alt={decorative ? '' : 'RelatAI'}
      className={cn('h-8 w-auto select-none', className)}
      draggable={false}
    />
  )
}

/**
 * Logo do sistema no visual “Papel”: o símbolo e o nome na cor do texto, sem destaque de cor (como
 * no protótipo). `size="lg"` para as telas de entrada. Acompanha claro e escuro sozinho.
 */
export function LogoWordmark({ className, size = 'md' }: { className?: string; size?: 'md' | 'lg' }) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex items-center font-semibold text-slate-950 select-none',
        size === 'lg' ? 'gap-3 text-2xl tracking-tight' : 'gap-2.5 text-[0.9375rem]',
        className,
      )}
    >
      <LogoMark className={size === 'lg' ? 'size-7' : 'size-[1.125rem]'} />
      RelatAI
    </span>
  )
}

/**
 * Símbolo da marca (três linhas) desenhado com a geometria do arquivo oficial
 * `relatai-icon.svg`, mas na cor do texto (`currentColor`) — para usar sobre fundos escuros.
 */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 48 48"
      aria-hidden
      className={cn('size-6', className)}
      fill="none"
      stroke="currentColor"
      strokeWidth={5.2}
      strokeLinecap="round"
    >
      <path d="M6 13H42M6 24H42M6 35H28" />
    </svg>
  )
}
