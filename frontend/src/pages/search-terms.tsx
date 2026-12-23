import { useCallback, useState } from 'react'
import { ChevronRight, TriangleAlert } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { api, type SearchTerm, type SearchTermChannel, type Video } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'

// Same rhythm as the videos: the hourly update may have brought new figures.
const RELOAD_MS = 60_000
// The channel list shows this many terms before "Show all"; a video shows fewer, in one line.
const CHANNEL_SHOWN = 10
const VIDEO_SHOWN = 3
const numbers = new Intl.NumberFormat('en')

/** Why a channel shows no terms, or null when it has some. */
function missing(channel: SearchTermChannel) {
  if (!channel.enabled) return 'Search terms are off for this channel. Turn them on in Settings.'
  if (!channel.connected) return 'Connect Google in Settings to see the searches that bring viewers.'
  if (channel.needs_reconnect) return 'Google no longer accepts this connection. Connect again in Settings.'
  if (channel.total.length === 0 && Object.keys(channel.videos).length === 0)
    return 'No search views yet. Google shares them 1 to 2 days after release.'
  return null
}

/** The channel's top terms, ranked, with the views each brought. */
function TopTerms({ terms, days }: { terms: SearchTerm[]; days: number }) {
  const [all, setAll] = useState(false)
  const shown = all ? terms : terms.slice(0, CHANNEL_SHOWN)
  return (
    <div className="flex flex-col gap-2 rounded-lg border bg-card p-4">
      <p className="text-foreground">
        <span className="font-semibold">Whole channel</span>
        <span className="text-muted-foreground"> · views from YouTube search, last {days} days</span>
      </p>
      {terms.length === 0 ? (
        <p>No search views in the last {days} days.</p>
      ) : (
        <ol className="gap-x-8 tabular-nums min-[761px]:columns-2">
          {shown.map((term, index) => (
            <li key={term.term} className="flex break-inside-avoid items-baseline gap-3 border-b py-1.5">
              <span className="w-5 shrink-0 text-right">{index + 1}</span>
              <span className="min-w-0 flex-1 truncate text-foreground" title={term.term}>
                {term.term}
              </span>
              <span>{numbers.format(term.views)}</span>
            </li>
          ))}
        </ol>
      )}
      {terms.length > CHANNEL_SHOWN && (
        <Button variant="outline" size="sm" className="self-start" onClick={() => setAll((current) => !current)}>
          {all ? `Show top ${CHANNEL_SHOWN}` : `Show all ${terms.length}`}
        </Button>
      )}
    </div>
  )
}

/** A video's top terms in one line, with their views: "wow classic 120 · hardcore guide 40 · +4 more". */
function VideoTerms({ terms }: { terms: SearchTerm[] }) {
  const more = terms.length - VIDEO_SHOWN
  return (
    <span className="truncate tabular-nums" title={terms.map((term) => `${term.term}: ${numbers.format(term.views)}`).join('\n')}>
      {terms.slice(0, VIDEO_SHOWN).map((term, index) => (
        <span key={term.term}>
          {index > 0 && ' · '}
          <span className="text-foreground">{term.term}</span> {numbers.format(term.views)}
        </span>
      ))}
      {more > 0 && ` · +${more} more`}
    </span>
  )
}

function ChannelTerms({ channel, videos, showName }: { channel: SearchTermChannel; videos: Video[]; showName: boolean }) {
  const reason = missing(channel)
  return (
    <section className="flex flex-col gap-3" aria-label={`Search terms of ${channel.name}`}>
      {showName && <h3 className="font-semibold text-foreground"><ChannelLink id={channel.id} name={channel.name} /></h3>}
      {channel.error && !channel.needs_reconnect && (
        <p role="alert" className="flex items-start gap-2 text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>Couldn't update the search terms: {channel.error.replace(/\.$/, '')}.</span>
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
          <TopTerms terms={channel.total} days={channel.days} />
          {videos.length > 0 && (
            <ul className="overflow-hidden rounded-lg border bg-card">
              {videos.map((video) => {
                const terms = channel.videos[String(video.id)]
                return (
                  <li
                    key={video.id}
                    className="grid grid-cols-1 items-baseline gap-x-4 gap-y-1 border-b px-4 py-2 last:border-b-0 min-[761px]:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]"
                  >
                    <span className="truncate text-foreground" title={video.title}>
                      {video.title}
                    </span>
                    {terms?.length ? <VideoTerms terms={terms} /> : <span>No search views yet</span>}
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

/** The YouTube searches that bring viewers, for each channel and the videos on the page; folded away. */
export function SearchTerms({ videos, channelId }: { videos: Video[]; channelId?: number }) {
  const load = useCallback((signal: AbortSignal) => api.searchTerms(signal), [])
  const { state } = useRequest(load, RELOAD_MS)
  if (state.status !== 'success') return null
  const channels = state.data.channels.filter((channel) => channelId === undefined || channel.id === channelId)
  if (channels.length === 0) return null
  return (
    <details className="group text-sm text-muted-foreground">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded-sm font-medium hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden="true" />
        Search terms that bring viewers
      </summary>
      <div className="flex flex-col gap-6 pt-2 pl-5">
        {channels.map((channel) => (
          <ChannelTerms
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
