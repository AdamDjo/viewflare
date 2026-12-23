import * as React from 'react'

import { cn } from '@/lib/utils'

/** A ruled surface, flat: the tone and the 1px border set it apart. */
function Card({ className, ...props }: React.ComponentProps<'div'>) {
  return <div data-slot="card" className={cn('rounded-lg border bg-card text-card-foreground', className)} {...props} />
}

export { Card }
