import { useCallback } from 'react'

import { api } from '@/lib/api'
import { useRequest } from '@/lib/use-request'

const REFRESH_MS = 30_000

function useHealth() {
  const load = useCallback((signal: AbortSignal) => api.health(signal), [])
  return useRequest(load, REFRESH_MS).state
}

/** Says when the local ViewFlare API stops answering, and nothing while it does. */
export function ApiStatus() {
  const state = useHealth()
  return (
    // Kept in the page while empty, so a screen reader hears it appear.
    <p role="status" className="flex items-center gap-2 text-sm font-semibold text-destructive empty:-ml-4">
      {state.status === 'error' && (
        <>
          <span aria-hidden="true" className="size-2 rounded-full bg-destructive" />
          API offline
        </>
      )}
    </p>
  )
}

/** The running version, for the sidebar's foot. */
export function ApiVersion() {
  const state = useHealth()
  if (state.status !== 'success') return null
  return (
    <p className="px-2 text-xs text-muted-foreground tabular-nums group-data-[collapsible=icon]:hidden">
      ViewFlare v{state.data.version}
    </p>
  )
}
