import { useCallback, type ReactNode } from 'react'
import { ArrowLeft } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Score, Studio, Thumbnail, Trend, Unknown } from '@/components/video-figures'
import { api, type Video, type VideoList } from '@/lib/api'
import { appHref, canGoBack } from '@/lib/filter'
import { count, dates, duration, gains, scores } from '@/lib/format'
import { useRequest } from '@/lib/use-request'
import { ApiError } from '@/pages/overview'

/** One video: what it is and the figures stored for it. */
export function VideoPage({ id }: { id: number }) {
  const load = useCallback((signal: AbortSignal) => api.videos({ video_id: id }, signal), [id])
  const { state, reload } = useRequest(load, 60_000)

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <Button asChild variant="ghost" size="sm" className="-ml-2 self-start">
        <a
          href={appHref('#/videos')}
          onClick={(event) => {
            if (!canGoBack()) return
            event.preventDefault()
            history.back()
          }}
        >
          <ArrowLeft />
          Back
        </a>
      </Button>
      {state.status === 'loading' ? (
        <Skeleton className="h-96 w-full" />
      ) : state.status === 'error' ? (
        <ApiError onRetry={reload} />
      ) : (
        <Details list={state.data} />
      )}
    </div>
  )
}

function Details({ list }: { list: VideoList }) {
  const video: Video | undefined = list.videos[0]
  if (!video) {
    return <p className="rounded-lg border bg-card p-5 text-muted-foreground">This video is not in ViewFlare.</p>
  }
  const connected = list.channels.some((channel) =>
    channel.accounts.some((account) => account.id === video.account_id && account.google.connected),
  )
  return (
    <article aria-labelledby="video-title" className="flex flex-col gap-4">
      <div className="max-w-md">
        <Thumbnail video={video} />
      </div>
      <div className="flex flex-col gap-1">
        <h2 id="video-title" className="text-lg font-semibold break-words text-balance">
          {video.title}
        </h2>
        <p className="text-sm text-muted-foreground">
          <ChannelLink id={video.channel_id} name={video.channel_name} className="font-semibold text-foreground" />
          {' · '}
          <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
          {video.is_short && ' · Short'}
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border tabular-nums sm:grid-cols-3">
        <Figure label="Views">{count(video.views, 'Hidden')}</Figure>
        <Figure label="Last 24h">
          {video.views_24h === null ? <Unknown reason="Not enough history yet" /> : gains.format(video.views_24h)}
          {video.rising && <span className="ml-2 text-xs font-semibold text-rising">Rising</span>}
        </Figure>
        <Figure label="Trend · 7 days">
          <Trend points={video.trend} />
        </Figure>
        <Figure label="Score">
          <Score video={video} />
        </Figure>
        <Figure label="Likes">{count(video.likes, 'Hidden')}</Figure>
        <Figure label="Comments">{count(video.comments, 'Off')}</Figure>
        <Figure label="Click rate">
          <Studio value={video.studio?.ctr} connected={connected} format={(v) => `${scores.format(v * 100)}%`} />
        </Figure>
        <Figure label="Avg. watched">
          <Studio value={video.studio?.avg_view_seconds} connected={connected} format={(v) => duration(Math.round(v))} />
        </Figure>
        <Figure label="New subs">
          <Studio value={video.studio?.subscribers_gained} connected={connected} format={(v) => gains.format(v)} />
        </Figure>
      </dl>
    </article>
  )
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="bg-card px-4 py-3">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-lg font-semibold">{children}</dd>
    </div>
  )
}
