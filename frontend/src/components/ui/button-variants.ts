import { cva } from 'class-variance-authority'

/**
 * Botões do visual “Papel”: cantos de 6 px, sem sombra. Principal quase preto (quase branco no
 * escuro); secundário com borda clara; perigo em vermelho só no texto e na borda. Exportado para
 * links com cara de botão (`<Link className={buttonVariants(…)}>`).
 */
export const buttonVariants = cva(
  'inline-flex shrink-0 items-center justify-center gap-2 rounded-lg font-medium whitespace-nowrap transition-colors ' +
    'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 ' +
    'disabled:pointer-events-none disabled:opacity-60',
  {
    variants: {
      variant: {
        primary: 'bg-primary text-on-primary hover:bg-primary-hover',
        secondary: 'border border-slate-200 bg-surface text-slate-950 hover:bg-slate-50',
        ghost: 'text-slate-700 hover:bg-ink/5 hover:text-slate-950',
        danger: 'border border-tag-red/25 bg-surface text-tag-red hover:bg-tag-red-bg',
      },
      size: {
        sm: 'h-[1.875rem] px-2.5 text-[0.8125rem]',
        md: 'h-9 px-3.5 text-sm',
      },
    },
    defaultVariants: { variant: 'primary', size: 'md' },
  },
)
