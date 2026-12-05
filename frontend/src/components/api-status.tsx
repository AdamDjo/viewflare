import { useCallback } from 'react'

import { api } from '@/lib/api'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

const REFRESH_MS = 30_000

/** Whether the local ViewFlare API answers, checked every 30 seconds. */
export function ApiStatus() {
  const load = useCallback((signal: AbortSignal) => api.health(signal), [])
  const { state } = useRequest(load, REFRESH_MS)

  const label =
    state.status === 'success'
      ? `API online · v${state.data.version}`
      : state.status === 'error'
        ? 'API offline'
        : 'Checking API…'

  return (
    <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground tabular-nums">
      <span
        aria-hidden="true"
        className={cn(
          'size-2 rounded-full',
          state.status === 'success' && 'bg-rising',
          state.status === 'error' && 'bg-destructive',
          state.status === 'loading' && 'animate-pulse bg-muted-foreground/50',
        )}
      />
      {label}
    </p>
  )
}
