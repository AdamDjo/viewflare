// Small signals between parts of the app that do not share state.

const OPEN = 'viewflare:open-setup'
const CHANGED = 'viewflare:connections-changed'
const CHANNELS = 'viewflare:channels-changed'

export const openSetupAssistant = () => window.dispatchEvent(new Event(OPEN))
export const announceConnectionsChanged = () => window.dispatchEvent(new Event(CHANGED))

/** A channel was renamed, archived or otherwise changed: the filter's list is out of date. */
export const announceChannelsChanged = () => window.dispatchEvent(new Event(CHANNELS))

/** Listen to one signal; returns what removes the listener. */
export function onSetupSignal(signal: 'open' | 'changed' | 'channels', listener: () => void): () => void {
  const name = { open: OPEN, changed: CHANGED, channels: CHANNELS }[signal]
  window.addEventListener(name, listener)
  return () => window.removeEventListener(name, listener)
}
