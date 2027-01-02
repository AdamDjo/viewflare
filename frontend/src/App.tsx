import { useCallback, useEffect, useMemo, useRef } from 'react'

import { ActionNotices } from '@/components/action-notices'
import { ApiStatus } from '@/components/api-status'
import { AppSidebar } from '@/components/app-sidebar'
import { ChannelBreadcrumb, VideoBreadcrumb } from '@/components/breadcrumb'
import { FilterBar } from '@/components/filter-bar'
import { SetupAssistant } from '@/components/setup-assistant'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import { Skeleton } from '@/components/ui/skeleton'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api'
import { useFilter, useHash, type Filter } from '@/lib/filter'
import { networksOf, OffNetworks } from '@/lib/networks'
import { channelId, isCalendar, useRoute, videoId, type RouteId } from '@/lib/routes'
import { announceChannelsChanged, onInboxRead, onSetupSignal } from '@/lib/setup-events'
import { useChannelActions } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'
import { AccountPage } from '@/pages/account'
import { CalendarPage } from '@/pages/calendar'
import { ChannelPage } from '@/pages/channel'
import { InboxPage } from '@/pages/inbox'
import { OverviewPage } from '@/pages/overview'
import { SettingsPage } from '@/pages/settings'
import { VideoPage } from '@/pages/video'
import { VideosPage } from '@/pages/videos'

// The filtered pages, and whether their figures follow the period.
const FILTERS: Partial<Record<RouteId, { periods: boolean }>> = {
  overview: { periods: true },
  channel: { periods: true },
  videos: { periods: true },
  inbox: { periods: false },
}

export default function App() {
  const route = useRoute()
  // Held here: archiving a channel leaves its page, and the confirmation must stay.
  const { act, say, notice, failure } = useChannelActions(announceChannelsChanged)
  const hash = useHash()
  const video = videoId(hash)
  const page = channelId(hash)
  const calendar = isCalendar(hash)
  const requested = useFilter()
  const loadChannels = useCallback((signal: AbortSignal) => api.filterChannels(signal), [])
  const { state: channelList, refresh: reloadChannels } = useRequest(loadChannels, 60_000)
  // Loaded again on every page change, so a channel added or archived in Settings shows.
  useEffect(() => reloadChannels(), [route, reloadChannels])
  useEffect(() => onSetupSignal('channels', reloadChannels), [reloadChannels])
  const channels = channelList.status === 'success' ? channelList.data : null
  const loadNetworks = useCallback((signal: AbortSignal) => api.networks(signal), [])
  const { state: networkList, refresh: reloadNetworks } = useRequest(loadNetworks, 60_000)
  useEffect(() => onSetupSignal('channels', reloadNetworks), [reloadNetworks])
  const off = useMemo(
    () => new Set((networkList.status === 'success' ? networkList.data : []).filter((n) => !n.on).map((n) => n.id)),
    [networkList],
  )
  const loadCounts = useCallback((signal: AbortSignal) => api.inboxCounts(signal), [])
  const { state: counts, refresh: reloadCounts } = useRequest(loadCounts, 60_000)
  useEffect(() => reloadCounts(), [route, reloadCounts])
  useEffect(() => onInboxRead(reloadCounts), [reloadCounts])
  const waiting = counts.status === 'success' ? (counts.data.comments ?? 0) + (counts.data.emails ?? 0) : 0
  // An unknown or archived channel means all channels, without an error.
  const channel =
    channels && !channels.some((item) => item.id === requested.channel) ? undefined : requested.channel
  const networks = networksOf(channels ?? [], page ?? channel)
  // A network without anything to show, or the only one there is, means all of them.
  const network =
    networks.length > 1 && requested.network && networks.includes(requested.network) ? requested.network : undefined
  const filter: Filter = { period: requested.period, channel, network }
  // Wait for the channel list before asking for one channel's or one network's figures.
  // And for the switches of Settings, so nothing of a network that is off shows for a moment.
  const checking =
    networkList.status === 'loading' ||
    ((requested.channel !== undefined || requested.network !== undefined) && channelList.status === 'loading')
  const open = channels?.find((channel) => channel.id === page)
  // Nothing to choose on a video, or on a channel that does not exist.
  const bar = video === undefined && !(route.id === 'channel' && !open) ? FILTERS[route.id] : undefined
  const name = open?.name
  const title = useRef<HTMLHeadingElement>(null)
  const firstRender = useRef(true)

  useEffect(() => {
    document.title = route.id === 'overview' ? 'ViewFlare' : `${name ?? route.label} · ViewFlare`
  }, [route, name])

  useEffect(() => {
    // Move focus to the new page's title so screen readers announce it; not on first load.
    if (firstRender.current) firstRender.current = false
    else title.current?.focus()
  }, [route, video, page])

  // Braces: scrollTo may return a promise, which React would take for a clean-up.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [route, video, page])

  return (
    <OffNetworks.Provider value={off}>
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
      <SetupAssistant offerYouTube={route.id === 'overview' && channels?.length === 0 && networkList.status === 'success' && !off.has('youtube')} />
      <SidebarProvider>
        <AppSidebar current={route} channels={channels ?? []} channel={page} waiting={waiting} say={say} />
        <SidebarInset>
          <header className="sticky top-0 z-10 shrink-0 border-b-2 border-foreground bg-background px-4 sm:px-6 lg:px-10">
            {/* The same column as the content below: their edges line up at every width. */}
            <div className="mx-auto flex min-h-16 w-full max-w-7xl flex-wrap items-center gap-x-4 gap-y-2 py-2">
              <div className="flex min-w-0 flex-1 items-center">
                {video !== undefined ? (
                  <VideoBreadcrumb key={video} id={video} title={title} />
                ) : route.id === 'channel' ? (
                  <ChannelBreadcrumb channel={open} title={title} />
                ) : (
                  <h1 ref={title} tabIndex={-1} className="font-heading outline-none text-3xl leading-none font-extrabold uppercase sm:text-4xl">
                    {route.label}
                  </h1>
                )}
              </div>
              {/* On a phone the sidebar is a sheet: its button sits at the end of the title line. */}
              <SidebarTrigger className="-mr-1 md:hidden" />
              <ApiStatus />
              {bar && channels && channels.length > 0 && (
                <div className="w-full md:w-auto">
                  {/* With no network connected, the period would change nothing. */}
                  {/* The calendar shows months, so the period would change nothing there either. */}
                  <FilterBar channels={channels} networks={networks} filter={filter} periods={bar.periods && !calendar && networks.length > 0} />
                </div>
              )}
            </div>
          </header>
          <main id="main" tabIndex={-1} className="flex flex-1 flex-col p-4 outline-none sm:p-6 lg:p-10">
            <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col">
            {video !== undefined ? (
              <VideoPage key={video} id={video} />
            ) : checking ? (
              <Skeleton className="h-64 w-full" />
            ) : route.id === 'settings' ? (
              <SettingsPage />
            ) : route.id === 'account' ? (
              <AccountPage />
            ) : route.id === 'overview' ? (
              <OverviewPage period={filter.period} network={filter.network} />
            ) : page !== undefined ? (
              <ChannelPage key={page} id={page} period={filter.period} network={filter.network} act={act} />
            ) : calendar ? (
              <CalendarPage filter={filter} />
            ) : route.id === 'videos' ? (
              <VideosPage filter={filter} />
            ) : (
              <InboxPage channel={filter.channel} network={filter.network} />
            )}
            <ActionNotices notice={notice} failure={failure} />
            </div>
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
    </OffNetworks.Provider>
  )
}
