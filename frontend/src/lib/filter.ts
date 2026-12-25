import { useMemo, useSyncExternalStore } from 'react'

import type { Platform } from '@/lib/api'
import { PLATFORM_LABELS } from '@/lib/format'

export const PERIODS = [7, 28, 90] as const
export type Period = (typeof PERIODS)[number]
export const DEFAULT_PERIOD: Period = 28

/** The channel, network and period shared by every page. No channel or network means all. */
export type Filter = { channel?: number; network?: Platform; period: Period }

function read(hash: string) {
  const [path, query] = (hash || '#/').split('?')
  return { path, params: new URLSearchParams(query) }
}

// A channel's own page names its channel in the path, not in the query.
const CHANNEL_PATH = /^#\/channels\/(\d+)/

/** The filter written in an address; anything invalid falls back to the default. */
function parse(path: string, params: URLSearchParams): Filter {
  const channel = Number(CHANNEL_PATH.exec(path)?.[1] ?? params.get('channel'))
  const period = Number(params.get('period'))
  const network = params.get('network')
  return {
    network: network !== null && Object.hasOwn(PLATFORM_LABELS, network) ? (network as Platform) : undefined,
    channel: Number.isInteger(channel) && channel > 0 ? channel : undefined,
    period: PERIODS.find((value) => value === period) ?? DEFAULT_PERIOD,
  }
}

function write(path: string, params: URLSearchParams, { channel, network, period }: Filter) {
  // Overview is always about all channels, and a channel page already names its own.
  if (channel === undefined || path === '#/' || CHANNEL_PATH.test(path)) params.delete('channel')
  else params.set('channel', String(channel))
  if (network === undefined) params.delete('network')
  else params.set('network', network)
  if (period === DEFAULT_PERIOD) params.delete('period')
  else params.set('period', String(period))
  const query = params.toString()
  return query ? `${path}?${query}` : path
}

/**
 * A link inside the app that keeps the current filter. A channel already named by `href`
 * wins over the current one.
 */
export function appHref(href: string): string {
  const here = read(window.location.hash)
  const current = parse(here.path, here.params)
  const { path, params } = read(href)
  return write(path, params, { ...current, channel: parse(path, params).channel ?? current.channel })
}

/** Change the filter on the current page. It adds a history entry, so Back undoes it. */
export function setFilter(change: Partial<Filter>) {
  const { path, params } = read(window.location.hash)
  const next = { ...parse(path, params), ...change }
  // Choosing a channel on Overview or on a channel page moves to that page.
  const choosing = 'channel' in change && (path === '#/' || CHANNEL_PATH.test(path))
  const target = choosing ? (next.channel ? `#/channels/${next.channel}` : '#/') : path
  window.location.hash = write(target, params, next)
}

/** The tab of the current page, written next to the filter. */
export function useTab(): string | null {
  return read(useHash()).params.get('tab')
}

export function setTab(tab: string) {
  const { path, params } = read(window.location.hash)
  params.set('tab', tab)
  window.location.hash = write(path, params, parse(path, params))
}

/** What each history entry remembers. It lives in the entry, so a reload keeps it. */
type Entry = { depth: number; from: string }

const entry = (): Entry | undefined => history.state?.viewflare
const remember = (value: Entry) => history.replaceState({ ...history.state, viewflare: value }, '')

if (!entry()) remember({ depth: 0, from: '' })
let last = { depth: entry()!.depth, hash: window.location.hash }
window.addEventListener('hashchange', () => {
  // A new entry has no memory yet; one reached by Back or Forward keeps its own.
  if (!entry()) remember({ depth: last.depth + 1, from: last.hash })
  last = { depth: entry()!.depth, hash: window.location.hash }
})

/** Whether Back would stay inside ViewFlare. */
export const canGoBack = () => (entry()?.depth ?? 0) > 0

/** The address the current page was opened from; empty when it was opened directly. */
export const cameFrom = () => entry()?.from ?? ''

function subscribe(onChange: () => void) {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

/** The current address, so a component renders again when it changes. */
export function useHash(): string {
  return useSyncExternalStore(subscribe, () => window.location.hash)
}

export function useFilter(): Filter {
  const hash = useHash()
  return useMemo(() => {
    const { path, params } = read(hash)
    return parse(path, params)
  }, [hash])
}
