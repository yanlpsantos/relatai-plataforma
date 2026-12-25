import { CircleAlert, CircleCheck, Info, TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

const styles = {
  error: { box: 'bg-tag-red-bg text-tag-red', Icon: CircleAlert },
  success: { box: 'bg-tag-green-bg text-tag-green', Icon: CircleCheck },
  info: { box: 'bg-tag-blue-bg text-tag-blue', Icon: Info },
  warning: { box: 'bg-tag-yellow-bg text-tag-yellow', Icon: TriangleAlert },
} as const

export function Alert({
  variant = 'info',
  children,
  className,
}: {
  variant?: keyof typeof styles
  children: ReactNode
  className?: string
}) {
  const { box, Icon } = styles[variant]
  return (
    <div
      role={variant === 'error' ? 'alert' : 'status'}
      className={cn('flex items-start gap-2 rounded-xl px-3.5 py-3 text-sm', box, className)}
    >
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

export function ErrorAlert({ children }: { children: ReactNode }) {
  return <Alert variant="error">{children}</Alert>
}
