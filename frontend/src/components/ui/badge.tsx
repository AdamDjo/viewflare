import * as React from 'react'

import { cn } from '@/lib/utils'

/** A short count beside a label. */
function Badge({ className, ...props }: React.ComponentProps<'span'>) {
  return (
    <span
      data-slot="badge"
      className={cn('inline-flex min-w-5 items-center justify-center rounded-full bg-muted px-1.5 text-xs font-semibold tabular-nums', className)}
      {...props}
    />
  )
}

export { Badge }
