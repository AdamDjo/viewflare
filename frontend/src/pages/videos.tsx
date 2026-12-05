import { useCallback, useState, type ReactNode } from 'react'
import { Clapperboard, LoaderCircle, RefreshCw, TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type ChannelVideos, type Video, type VideoAccount, type VideoList } from '@/lib/api'
import { useRequest } from '@/lib/use-request'
import { ApiError } from '@/pages/overview'

const numbers = new Intl.NumberFormat('en')
const dates = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric' })

export function VideosPage() {
  const load = useCallback((signal: AbortSignal) => api.videos(signal), [])
  const { state, reload } = useRequest(load)
  // The list a refresh returned, shown in place of the first load.
  const [fresh, setFresh] = useState<VideoList | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  const refreshVideos = useCallback(async () => {
    setRefreshing(true)
    setFailure(null)
    try {
      setFresh(await api.refreshVideos())
    } catch (caught) {
      setFailure(caught instanceof Error ? caught.message : String(caught))
    } finally {
      setRefreshing(false)
    }
  }, [])

  if (state.status === 'loading') return <VideosSkeleton />
  if (state.status === 'error') return <ApiError onRetry={reload} />
  const list = fresh ?? state.data
  if (list.channels.length === 0) return <NoYouTubeChannel />

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-10">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted-foreground tabular-nums">
          YouTube quota today: {numbers.format(list.quota.used)} of {numbers.format(list.quota.limit)} units
        </p>
        <Button onClick={refreshVideos} disabled={refreshing}>
          {refreshing ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}
          {refreshing ? 'Refreshing…' : 'Refresh videos'}
        </Button>
      </div>
      {failure && <ErrorNote>{failure}</ErrorNote>}
      {list.channels.map((channel) => (
        <ChannelSection key={channel.id} channel={channel} />
      ))}
    </div>
  )
}

function ChannelSection({ channel }: { channel: ChannelVideos }) {
  const titleId = `channel-${channel.id}-videos`
  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-3">
      <div className="flex flex-col gap-1 border-b border-border pb-3">
        <h2 id={titleId} className="font-heading text-4xl leading-none font-extrabold uppercase">
          {channel.name}
        </h2>
        {channel.accounts.map((account) => (
          <SyncStatus key={account.id} account={account} count={channel.videos.length} />
        ))}
      </div>
      {channel.videos.length > 0 && <VideoTable channel={channel} />}
    </section>
  )
}

function SyncStatus({ account, count }: { account: VideoAccount; count: number }) {
  const handle = account.handle ? `${account.handle}: ` : ''
  if (account.videos_error) {
    return (
      <ErrorNote>
        {handle}couldn't refresh: {account.videos_error.replace(/\.$/, '')}.
        {account.videos_synced_at && ` Showing stats from ${since(account.videos_synced_at)}.`}
      </ErrorNote>
    )
  }
  return (
    <p className="text-sm text-muted-foreground tabular-nums">
      {account.videos_synced_at
        ? `${handle}${numbers.format(count)} ${count === 1 ? 'video' : 'videos'}, updated ${since(account.videos_synced_at)}`
        : `${handle}not fetched yet. Refresh videos to load them.`}
    </p>
  )
}

function VideoTable({ channel }: { channel: ChannelVideos }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[40rem] text-sm tabular-nums">
        <caption className="sr-only">Videos of {channel.name}, newest first</caption>
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            <th scope="col" className="py-2 pr-4 font-medium">
              Video
            </th>
            <th scope="col" className="py-2 pr-4 font-medium whitespace-nowrap">
              Released
            </th>
            <th scope="col" className="py-2 pr-4 text-right font-medium">
              Views
            </th>
            <th scope="col" className="py-2 pr-4 text-right font-medium">
              Likes
            </th>
            <th scope="col" className="py-2 text-right font-medium">
              Comments
            </th>
          </tr>
        </thead>
        <tbody>
          {channel.videos.map((video) => (
            <VideoRow key={video.id} video={video} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function VideoRow({ video }: { video: Video }) {
  return (
    <tr className="border-b border-border last:border-b-0">
      <td className="py-2 pr-4">
        <a
          href={video.url}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-3 rounded-sm font-medium hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          {video.thumbnail_url ? (
            <img src={video.thumbnail_url} alt="" loading="lazy" className="aspect-video w-24 shrink-0 rounded-sm bg-muted object-cover" />
          ) : (
            <span className="flex aspect-video w-24 shrink-0 items-center justify-center rounded-sm bg-muted">
              <Clapperboard className="size-4 text-muted-foreground" aria-hidden="true" />
            </span>
          )}
          <span className="line-clamp-2 text-pretty">{video.title}</span>
        </a>
      </td>
      <td className="py-2 pr-4 whitespace-nowrap text-muted-foreground">
        <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
      </td>
      <td className="py-2 pr-4 text-right">{count(video.views, 'Hidden')}</td>
      <td className="py-2 pr-4 text-right">{count(video.likes, 'Hidden')}</td>
      <td className="py-2 text-right">{count(video.comments, 'Off')}</td>
    </tr>
  )
}

/** A count, or a muted word when the platform does not share it. */
function count(value: number | null, missing: string) {
  return value === null ? <span className="text-muted-foreground">{missing}</span> : numbers.format(value)
}

/** "5 minutes ago", from an ISO date. */
function since(iso: string) {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60_000)
  const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  if (Math.abs(minutes) < 60) return relative.format(minutes, 'minute')
  if (Math.abs(minutes) < 60 * 24) return relative.format(Math.round(minutes / 60), 'hour')
  return relative.format(Math.round(minutes / (60 * 24)), 'day')
}

function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  )
}

function NoYouTubeChannel() {
  return (
    <section
      aria-labelledby="no-videos-title"
      className="mx-auto flex w-full max-w-3xl flex-col gap-3 rounded-lg border border-border bg-card p-6 sm:p-8"
    >
      <Clapperboard className="size-6 text-muted-foreground" aria-hidden="true" />
      <h2 id="no-videos-title" className="text-lg font-semibold">
        No YouTube channel yet
      </h2>
      <p className="max-w-[60ch] text-pretty text-muted-foreground">
        Add a channel with its YouTube link, and every video it publishes appears here with its
        release date, views, likes and comments.
      </p>
      <div>
        <Button asChild variant="outline">
          <a href="#/settings">Add a channel</a>
        </Button>
      </div>
    </section>
  )
}

function VideosSkeleton() {
  return (
    <div role="status" aria-label="Loading videos" className="mx-auto flex w-full max-w-5xl flex-col gap-3">
      <Skeleton className="h-10 w-2/3" />
      {Array.from({ length: 6 }, (_, index) => (
        <Skeleton key={index} className="h-14" />
      ))}
    </div>
  )
}
