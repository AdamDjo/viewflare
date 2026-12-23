import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

import { Card } from '@/components/ui/card'

/** One large figure with its label and icon. */
export function StatCard({ icon: Icon, label, children }: { icon: LucideIcon; label: string; children: ReactNode }) {
  return (
    <Card className="flex min-w-0 flex-col gap-1 p-3 sm:p-5">
      <dt className="flex items-center gap-2 text-sm text-muted-foreground">
        <Icon className="hidden size-4 shrink-0 sm:block" aria-hidden="true" />
        {label}
      </dt>
      <dd className="mt-auto text-xl font-semibold tabular-nums sm:text-3xl">{children}</dd>
    </Card>
  )
}
