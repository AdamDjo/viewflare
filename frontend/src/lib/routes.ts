import { useSyncExternalStore } from 'react'
import { Clapperboard, Inbox, LayoutDashboard, Settings, Tv, UserRound, type LucideIcon } from 'lucide-react'

export type RouteId = 'overview' | 'channel' | 'videos' | 'inbox' | 'settings' | 'account'

export type Route = { id: RouteId; path: string; label: string; icon: LucideIcon }

export const ROUTES: Route[] = [
  { id: 'overview', path: '#/', label: 'Overview', icon: LayoutDashboard },
  { id: 'videos', path: '#/videos', label: 'Videos', icon: Clapperboard },
  { id: 'inbox', path: '#/inbox', label: 'Inbox', icon: Inbox },
  { id: 'settings', path: '#/settings', label: 'Settings', icon: Settings },
]

/** The page of one channel; the sidebar lists the channels themselves. */
const CHANNEL: Route = { id: 'channel', path: '#/channels', label: 'Channel', icon: Tv }

/** The person's own data; reached from their menu at the foot of the sidebar. */
export const ACCOUNT: Route = { id: 'account', path: '#/account', label: 'My account', icon: UserRound }

/** The video a `#/videos/<id>` address asks for. */
export function videoId(hash: string): number | undefined {
  const found = /^#\/videos\/(\d+)\/?(\?|$)/.exec(hash)
  return found ? Number(found[1]) : undefined
}

/** The calendar view of Videos. */
export const CALENDAR = '#/videos/calendar'
export const isCalendar = (hash: string) => /^#\/videos\/calendar\/?(\?|$)/.test(hash)

/** The channel a `#/channels/<id>` address asks for. */
export function channelId(hash: string): number | undefined {
  const found = /^#\/channels\/(\d+)\/?(\?|$)/.exec(hash)
  return found ? Number(found[1]) : undefined
}

function currentRoute(): Route {
  // Ignore a query and a trailing slash: `#/videos/?x=1` is the Videos page.
  const path = (window.location.hash || '#/').split('?')[0].replace(/(.)\/$/, '$1')
  // `#/videos/12` is the page of one video, under Videos.
  if (videoId(path) !== undefined || isCalendar(path)) return ROUTES.find((route) => route.id === 'videos')!
  if (channelId(path) !== undefined) return CHANNEL
  if (path === ACCOUNT.path) return ACCOUNT
  return ROUTES.find((route) => route.path === path) ?? ROUTES[0]
}

/**
 * Old and unknown addresses are rewritten where they stand: no history entry is added, so
 * Back never lands on them again.
 */
function normalizeHash() {
  const [path, query = ''] = window.location.hash.split('?')
  // The sign-in screen's own addresses: it reads them before the app shows.
  if (path === '#/sign-in' || path.startsWith('#/invite/')) return
  const params = new URLSearchParams(query)
  const insights = /^#\/insights\/?$/.test(path)
  const channel = Number(params.get('channel'))
  let target: string
  // Comments moved into the Inbox, which keeps their channel.
  const comments = /^#\/comments\/?$/.test(path)
  if (comments) {
    target = '#/inbox'
  } else if ((insights || path === '#/' || path === '') && Number.isInteger(channel) && channel > 0) {
    target = `#/channels/${channel}`
  } else if (insights || (path && path !== '#/' && currentRoute().id === 'overview')) {
    target = '#/'
  } else return
  if (!comments) params.delete('channel')
  const rest = params.toString()
  history.replaceState(history.state, '', rest ? `${target}?${rest}` : target)
}

// Before React subscribes, so no page ever renders an old address.
normalizeHash()
window.addEventListener('hashchange', normalizeHash)

function subscribe(onChange: () => void) {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

/** Hash-based routing: the backend serves one page, so no server routes are needed. */
export function useRoute(): Route {
  return useSyncExternalStore(subscribe, currentRoute)
}
