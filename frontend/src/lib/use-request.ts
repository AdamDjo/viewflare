import { useCallback, useEffect, useState } from 'react'

export type RequestState<T> =
  | { status: 'loading' }
  | { status: 'error'; error: Error }
  | { status: 'success'; data: T }

/** Runs `load` on mount and on `reload()`, optionally every `refreshMs`. */
export function useRequest<T>(load: (signal: AbortSignal) => Promise<T>, refreshMs?: number) {
  const [state, setState] = useState<RequestState<T>>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState({ status: 'error', error: error instanceof Error ? error : new Error(String(error)) })
      })
    const timer = refreshMs ? window.setTimeout(() => setAttempt((n) => n + 1), refreshMs) : undefined
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [load, refreshMs, attempt])

  const reload = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((n) => n + 1)
  }, [])

  /** Load again without going back to the loading state, so the page does not flicker. */
  const refresh = useCallback(() => setAttempt((n) => n + 1), [])

  return { state, reload, refresh }
}
