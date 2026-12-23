import { useCallback } from 'react'
import { ChevronRight, TriangleAlert } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { api, type TrafficChannel, type TrafficSource, type TrafficSourceKey, type Video } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

// Same rhythm as the videos: the hourly update may have brought new figures.
const RELOAD_MS = 60_000
const numbers = new Intl.NumberFormat('en')
const shares = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 0 })

/**
 * One shade per source, the same everywhere. Ink and indigo only: vermilion, amber, teal and
 * marigold are reserved (errors, late data, rising, brand), so sources alternate ink and indigo
 * in fading steps, and every bar has its figures in words next to it.
 */
const TONES: Record<TrafficSourceKey, string> = {
  search: 'bg-chart-4',
  suggested: 'bg-foreground',
  shorts: 'bg-chart-4/55',
  browse: 'bg-foreground/55',
  external: 'bg-chart-4/30',
  channel: 'bg-foreground/30',
  playlists: 'bg-foreground/15',
  other: 'bg-border',
}

function total(sources: TrafficSource[]) {
  return sources.reduce((sum, source) => sum + source.views, 0)
}

/** A share in words; a source too small to round to 1% still shows it exists. */
function share(views: number, sum: number) {
  return views / sum < 0.005 ? '<1%' : shares.format(views / sum)
}

/** The whole split as one bar; the text next to it says the same for screen readers. */
function SplitBar({ sources, className }: { sources: TrafficSource[]; className?: string }) {
  const sum = total(sources)
  return (
    <span aria-hidden="true" className={cn('flex h-2 overflow-hidden rounded-full bg-muted', className)}>
      {sources.map((source) => (
        <span
          key={source.source}
          className={cn('h-full border-r border-card last:border-r-0', TONES[source.source])}
          style={{ width: `${(source.views / sum) * 100}%` }}
        />
      ))}
    </span>
  )
}

function Legend({ sources }: { sources: TrafficSource[] }) {
  const sum = total(sources)
  return (
    <ul className="grid grid-cols-1 gap-x-6 gap-y-1 tabular-nums min-[561px]:grid-cols-2 min-[961px]:grid-cols-4">
      {sources.map((source) => (
        <li key={source.source} className="flex items-center gap-2">
          <span aria-hidden="true" className={cn('size-2.5 shrink-0 rounded-full', TONES[source.source])} />
          <span className="text-foreground">{source.label}</span>
          <span className="ml-auto font-semibold text-foreground min-[561px]:ml-0">{share(source.views, sum)}</span>
          <span>{numbers.format(source.views)}</span>
        </li>
      ))}
    </ul>
  )
}

/** Why a channel shows no split, or null when it has one. */
function missing(channel: TrafficChannel) {
  if (!channel.enabled) return 'Traffic sources are off for this channel. Turn them on in Settings.'
  if (!channel.connected) return 'Connect Google in Settings to see where views come from.'
  if (channel.needs_reconnect) return 'Google no longer accepts this connection. Connect again in Settings.'
  if (channel.total.length === 0) return 'No data yet. Google shares it 1 to 2 days after release.'
  return null
}

/** The top sources of a video, in words: "Search 62% · Suggested videos 21%". */
function topSources(sources: TrafficSource[]) {
  const sum = total(sources)
  return sources
    .slice(0, 2)
    .map((source) => `${source.label} ${share(source.views, sum)}`)
    .join(' · ')
}

function ChannelSplit({ channel, videos, showName }: { channel: TrafficChannel; videos: Video[]; showName: boolean }) {
  const reason = missing(channel)
  return (
    <section className="flex flex-col gap-3" aria-label={`Traffic sources of ${channel.name}`}>
      {showName && <h3 className="font-semibold text-foreground"><ChannelLink id={channel.id} name={channel.name} /></h3>}
      {channel.error && !channel.needs_reconnect && (
        <p role="alert" className="flex items-start gap-2 text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>Couldn't update the traffic sources: {channel.error.replace(/\.$/, '')}.</span>
        </p>
      )}
      {reason ? (
        <p>
          {reason}{' '}
          {reason.includes('Settings') && (
            <a href={appHref('#/settings')} className="font-medium text-foreground underline underline-offset-2">
              Open Settings
            </a>
          )}
        </p>
      ) : (
        <>
          <div className="flex flex-col gap-2 rounded-lg border bg-card p-4">
            <p className="text-foreground">
              <span className="font-semibold">Whole channel</span>
              <span className="text-muted-foreground"> · {numbers.format(total(channel.total))} views since the oldest tracked video</span>
            </p>
            <SplitBar sources={channel.total} className="h-3" />
            <Legend sources={channel.total} />
          </div>
          {videos.length > 0 && (
            <ul className="overflow-hidden rounded-lg border bg-card">
              {videos.map((video) => {
                const sources = channel.videos[String(video.id)]
                return (
                  <li
                    key={video.id}
                    className="grid grid-cols-1 items-center gap-x-4 gap-y-1 border-b px-4 py-2 last:border-b-0 min-[761px]:grid-cols-[minmax(0,1fr)_12rem_16rem]"
                  >
                    <span className="truncate text-foreground" title={video.title}>
                      {video.title}
                    </span>
                    {sources?.length ? (
                      <>
                        <SplitBar sources={sources} />
                        <span className="tabular-nums">{topSources(sources)}</span>
                      </>
                    ) : (
                      <span className="min-[761px]:col-span-2">No data yet</span>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

/** Where views come from, for each channel and for the videos on the page; folded away. */
export function TrafficSources({ videos, channelId }: { videos: Video[]; channelId?: number }) {
  const load = useCallback((signal: AbortSignal) => api.traffic(signal), [])
  const { state } = useRequest(load, RELOAD_MS)
  if (state.status !== 'success') return null
  const channels = state.data.channels.filter((channel) => channelId === undefined || channel.id === channelId)
  if (channels.length === 0) return null
  return (
    <details className="group text-sm text-muted-foreground">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded-sm font-medium hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden="true" />
        Where views come from
      </summary>
      <div className="flex flex-col gap-6 pt-2 pl-5">
        {channels.map((channel) => (
          <ChannelSplit
            key={channel.id}
            channel={channel}
            videos={videos.filter((video) => video.channel_id === channel.id)}
            showName={channels.length > 1}
          />
        ))}
      </div>
    </details>
  )
}
