// Small signals between the setup assistant (mounted in App) and the Settings page.

const OPEN = 'viewflare:open-setup'
const CHANGED = 'viewflare:connections-changed'

export const openSetupAssistant = () => window.dispatchEvent(new Event(OPEN))
export const announceConnectionsChanged = () => window.dispatchEvent(new Event(CHANGED))

/** Listen to one signal; returns what removes the listener. */
export function onSetupSignal(signal: 'open' | 'changed', listener: () => void): () => void {
  const name = signal === 'open' ? OPEN : CHANGED
  window.addEventListener(name, listener)
  return () => window.removeEventListener(name, listener)
}
