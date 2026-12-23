import { useSyncExternalStore } from 'react'
import { Clapperboard, Inbox, LayoutDashboard, MessageSquareText, Settings, Sparkles, type LucideIcon } from 'lucide-react'

export type RouteId = 'overview' | 'videos' | 'insights' | 'comments' | 'inbox' | 'settings'

export type Route = { id: RouteId; path: string; label: string; icon: LucideIcon; isNew?: boolean }

export const ROUTES: Route[] = [
  { id: 'overview', path: '#/', label: 'Overview', icon: LayoutDashboard },
  { id: 'videos', path: '#/videos', label: 'Videos', icon: Clapperboard },
  { id: 'insights', path: '#/insights', label: 'Insights', icon: Sparkles, isNew: true },
  { id: 'comments', path: '#/comments', label: 'Comments', icon: MessageSquareText },
  { id: 'inbox', path: '#/inbox', label: 'Inbox', icon: Inbox },
  { id: 'settings', path: '#/settings', label: 'Settings', icon: Settings },
]

/** The video a `#/videos/<id>` address asks for. */
export function videoId(hash: string): number | undefined {
  const found = /^#\/videos\/(\d+)\/?(\?|$)/.exec(hash)
  return found ? Number(found[1]) : undefined
}

function currentRoute(): Route {
  // Ignore a query and a trailing slash: `#/videos/?x=1` is the Videos page.
  const path = (window.location.hash || '#/').split('?')[0].replace(/(.)\/$/, '$1')
  // `#/videos/12` is the page of one video, under Videos.
  if (videoId(path) !== undefined) return ROUTES[1]
  return ROUTES.find((route) => route.path === path) ?? ROUTES[0]
}

// An unknown page falls back to Overview: make the address say so too.
function normalizeHash() {
  const route = currentRoute()
  const [path, query] = window.location.hash.split('?')
  if (route.id === 'overview' && path && path !== '#/') {
    history.replaceState(null, '', query ? `#/?${query}` : '#/')
  }
}

function subscribe(onChange: () => void) {
  const handle = () => {
    normalizeHash()
    onChange()
  }
  normalizeHash()
  window.addEventListener('hashchange', handle)
  return () => window.removeEventListener('hashchange', handle)
}

/** Hash-based routing: the backend serves one page, so no server routes are needed. */
export function useRoute(): Route {
  return useSyncExternalStore(subscribe, currentRoute)
}
