import { useState, type RefObject } from 'react'

/**
 * For `onCloseAutoFocus` of a dialog without a `DialogTrigger`, which Radix leaves on the page's
 * body: back to `returnTo`, else to what had focus when it opened, else to the page.
 */
export function useReturnFocus(returnTo?: RefObject<HTMLElement | null>) {
  const [opener] = useState(() => document.activeElement as HTMLElement | null)
  return (event: Event) => {
    event.preventDefault()
    const target = returnTo?.current ?? (opener?.isConnected && opener !== document.body ? opener : null)
    ;(target ?? document.getElementById('main'))?.focus()
  }
}
