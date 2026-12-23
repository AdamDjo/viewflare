import { useCallback, useRef, useState } from 'react'

/** Run one change to a channel, then say what happened. False when it failed. */
export type Act = (change: () => Promise<unknown>, done: string) => Promise<boolean>

/** The changes made from a channel menu, with their confirmation and error. */
export function useChannelActions(onChanged: () => void) {
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)

  /** Show a small confirmation that fades after a few seconds. */
  const say = useCallback((text: string, ms = 5000) => {
    setNotice(text)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setNotice(''), ms)
  }, [])

  const act: Act = useCallback(
    async (change, done) => {
      setFailure(null)
      setNotice('')
      clearTimeout(timer.current)
      try {
        await change()
      } catch (caught) {
        setFailure(caught instanceof Error ? caught.message : String(caught))
        return false
      }
      say(done, 4000)
      onChanged()
      return true
    },
    [onChanged, say],
  )

  return { act, say, fail: setFailure, notice, failure }
}
