import { useCallback, useEffect, useRef } from 'react'

import { ApiStatus } from '@/components/api-status'
import { AppSidebar } from '@/components/app-sidebar'
import { FilterBar } from '@/components/filter-bar'
import { SetupAssistant } from '@/components/setup-assistant'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import { Skeleton } from '@/components/ui/skeleton'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api'
import { useFilter, useHash, type Filter } from '@/lib/filter'
import { useRoute, videoId, type RouteId } from '@/lib/routes'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { CommentsPage } from '@/pages/comments'
import { ComingSoonPage } from '@/pages/coming-soon'
import { InsightsPage } from '@/pages/insights'
import { OverviewPage } from '@/pages/overview'
import { SettingsPage } from '@/pages/settings'
import { VideoPage } from '@/pages/video'
import { VideosPage } from '@/pages/videos'

// The pages that follow the shared filter. Insights follows the channel only.
const FILTERED: RouteId[] = ['overview', 'videos', 'insights', 'comments', 'inbox']

export default function App() {
  const route = useRoute()
  const hash = useHash()
  const video = videoId(hash)
  const requested = useFilter()
  const loadChannels = useCallback((signal: AbortSignal) => api.filterChannels(signal), [])
  const { state: channelList, refresh: reloadChannels } = useRequest(loadChannels, 60_000)
  // Loaded again on every page change, so a channel added or archived in Settings shows.
  useEffect(() => reloadChannels(), [route, reloadChannels])
  useEffect(() => onSetupSignal('channels', reloadChannels), [reloadChannels])
  const channels = channelList.status === 'success' ? channelList.data : null
  // An unknown or archived channel means all channels, without an error.
  const filter: Filter = {
    period: requested.period,
    channel:
      channels && !channels.some((channel) => channel.id === requested.channel) ? undefined : requested.channel,
  }
  // Wait for the channel list before asking for one channel's figures.
  const checking = requested.channel !== undefined && channelList.status === 'loading'
  const filtered = FILTERED.includes(route.id) && video === undefined
  const title = useRef<HTMLHeadingElement>(null)
  const firstRender = useRef(true)

  useEffect(() => {
    document.title = route.id === 'overview' ? 'ViewFlare' : `${route.label} · ViewFlare`
    // Move focus to the new page's title so screen readers announce it; not on first load.
    if (firstRender.current) firstRender.current = false
    else title.current?.focus()
  }, [route, video])

  // Braces: scrollTo may return a promise, which React would take for a clean-up.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [route, video])

  return (
    <TooltipProvider>
      <a
        href="#main"
        onClick={(event) => {
          event.preventDefault()
          document.getElementById('main')?.focus()
        }}
        className="sr-only z-50 rounded-md bg-primary px-3 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <SetupAssistant />
      <SidebarProvider>
        <AppSidebar current={route} />
        <SidebarInset>
          <header className="sticky top-0 z-10 flex min-h-16 shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b bg-background px-4 py-2 sm:px-6">
            <SidebarTrigger className="-ml-1" />
            <h1 ref={title} tabIndex={-1} className="font-heading outline-none text-3xl leading-none font-extrabold uppercase">
              {route.label}
            </h1>
            <div className="ml-auto">
              <ApiStatus />
            </div>
            {filtered && channels && channels.length > 0 && (
              <div className="flex w-full min-w-0 md:w-auto">
                <FilterBar channels={channels} filter={filter} periods={route.id !== 'insights'} />
              </div>
            )}
          </header>
          <main id="main" tabIndex={-1} className="flex flex-1 flex-col p-4 outline-none sm:p-6 lg:p-10">
            {video !== undefined ? (
              <VideoPage key={video} id={video} />
            ) : route.id === 'settings' ? (
              <SettingsPage />
            ) : checking ? (
              <Skeleton className="mx-auto h-64 w-full max-w-5xl" />
            ) : route.id === 'overview' ? (
              <OverviewPage filter={filter} />
            ) : route.id === 'videos' ? (
              <VideosPage filter={filter} />
            ) : route.id === 'comments' ? (
              <CommentsPage channel={filter.channel} />
            ) : route.id === 'insights' ? (
              <InsightsPage channel={filter.channel} />
            ) : (
              <ComingSoonPage route={route} />
            )}
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
