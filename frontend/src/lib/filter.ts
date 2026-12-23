import { useMemo, useSyncExternalStore } from 'react'

export const PERIODS = [7, 28, 90] as const
export type Period = (typeof PERIODS)[number]
export const DEFAULT_PERIOD: Period = 28

/** The channel and period shared by every page. No channel means all of them. */
export type Filter = { channel?: number; period: Period }

function read(hash: string) {
  const [path, query] = (hash || '#/').split('?')
  return { path, params: new URLSearchParams(query) }
}

/** The filter written in an address; anything invalid falls back to the default. */
function parse(params: URLSearchParams): Filter {
  const channel = Number(params.get('channel'))
  const period = Number(params.get('period'))
  return {
    channel: Number.isInteger(channel) && channel > 0 ? channel : undefined,
    period: PERIODS.find((value) => value === period) ?? DEFAULT_PERIOD,
  }
}

function write(path: string, params: URLSearchParams, { channel, period }: Filter) {
  if (channel === undefined) params.delete('channel')
  else params.set('channel', String(channel))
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
  const current = parse(read(window.location.hash).params)
  const { path, params } = read(href)
  return write(path, params, { ...current, channel: parse(params).channel ?? current.channel })
}

/** Change the filter on the current page. It adds a history entry, so Back undoes it. */
export function setFilter(change: Partial<Filter>) {
  const { path, params } = read(window.location.hash)
  window.location.hash = write(path, params, { ...parse(params), ...change })
}

/** The tab of the current page, written next to the filter. */
export function useTab(): string | null {
  return read(useHash()).params.get('tab')
}

export function setTab(tab: string) {
  const { path, params } = read(window.location.hash)
  params.set('tab', tab)
  window.location.hash = write(path, params, parse(params))
}

let navigations = 0
window.addEventListener('hashchange', () => navigations++)

/** Whether Back would stay inside ViewFlare. */
export const canGoBack = () => navigations > 0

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
  return useMemo(() => parse(read(hash).params), [hash])
}
