import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

import { Card } from '@/components/ui/card'

/** One large figure with its label and icon. */
export function StatCard({
  icon: Icon,
  label,
  hint,
  children,
}: {
  icon: LucideIcon
  label: string
  /** What the figure is compared with, or why it is missing. */
  hint?: string
  children: ReactNode
}) {
  return (
    <Card className="flex min-w-0 flex-col gap-1 p-3 sm:p-5">
      <dt className="flex min-h-10 items-start gap-2 text-sm text-muted-foreground sm:min-h-0 sm:items-center">
        <Icon className="hidden size-4 shrink-0 sm:block" aria-hidden="true" />
        {label}
      </dt>
      <dd className="text-xl font-semibold tabular-nums sm:text-3xl">{children}</dd>
      {hint && <dd className="text-xs text-muted-foreground sm:text-sm">{hint}</dd>}
    </Card>
  )
}
