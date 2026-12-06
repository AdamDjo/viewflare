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

function currentRoute(): Route {
  // Ignore a query and a trailing slash: `#/videos/?x=1` is the Videos page.
  const path = (window.location.hash || '#/').split('?')[0].replace(/(.)\/$/, '$1')
  return ROUTES.find((route) => route.path === path) ?? ROUTES[0]
}

// An unknown page falls back to Overview: make the address say so too.
function normalizeHash() {
  const route = currentRoute()
  if (route.id === 'overview' && window.location.hash && window.location.hash !== '#/') {
    history.replaceState(null, '', '#/')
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
