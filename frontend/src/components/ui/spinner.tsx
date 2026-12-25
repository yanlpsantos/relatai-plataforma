import { LoaderCircle } from 'lucide-react'

import { cn } from '@/lib/utils'

export function Spinner({ className }: { className?: string }) {
  return <LoaderCircle aria-hidden className={cn('size-4 animate-spin', className)} />
}

export function FullPageSpinner({ label }: { label: string }) {
  return (
    <div role="status" className="flex min-h-svh items-center justify-center gap-3 text-slate-500">
      <Spinner className="size-5" />
      <span className="text-sm">{label}</span>
    </div>
  )
}
