import * as React from 'react'

import { cn } from '@/lib/utils'

// The poster offset: an ink frame with the accent printed out of register behind it. Only for
// the cards that carry figures, so they stand out from rows, menus and the filter.
const OFFSET = {
  lg: 'border-2 border-foreground shadow-[6px_6px_0_var(--pop)]',
  sm: 'border-2 border-foreground shadow-[4px_4px_0_var(--pop)]',
}

/** A ruled surface, flat; `offset` for a channel card (`lg`) or a figure card (`sm`). */
function Card({ className, offset, ...props }: React.ComponentProps<'div'> & { offset?: keyof typeof OFFSET }) {
  return <div data-slot="card" className={cn('rounded-lg border bg-card text-card-foreground', offset && OFFSET[offset], className)} {...props} />
}

export { Card }
