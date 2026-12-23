import { useCallback, type ReactNode } from 'react'
import { ArrowLeft, ExternalLink } from 'lucide-react'

import { ChangeLog } from '@/components/change-log'
import { ChannelLink } from '@/components/channel-link'
import { Retention } from '@/components/retention-curve'
import { SearchTerms } from '@/components/search-terms'
import { TrafficSources } from '@/components/traffic-sources'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Missing, Thumbnail, Trend, Verdict } from '@/components/video-figures'
import { api, type Video } from '@/lib/api'
import { appHref, canGoBack } from '@/lib/filter'
import { count, dates, duration, gains, percents, rate } from '@/lib/format'
import { useRequest } from '@/lib/use-request'
import { CommentRow } from '@/pages/comments'
import { ApiError } from '@/pages/overview'

/** Everything stored about one video. A part that could not be read is null. */
async function loadVideo(id: number, signal: AbortSignal) {
  const part = <T,>(request: Promise<T>) => request.catch(() => null)
  const [list, retention, traffic, reach, search, changes, comments] = await Promise.all([
    api.videos({ video_id: id }, signal),
    part(api.retention([id], signal)),
    part(api.traffic(signal)),
    part(api.reach(id, signal)),
    part(api.searchTerms(signal)),
    part(api.changes(signal, id)),
    part(api.comments(signal, id)),
  ])
  return { list, retention, traffic, reach, search, changes, comments }
}

type Loaded = Awaited<ReturnType<typeof loadVideo>>

/** One video: how it does, its figures, then what explains them. */
export function VideoPage({ id }: { id: number }) {
  const load = useCallback((signal: AbortSignal) => loadVideo(id, signal), [id])
  const { state, reload } = useRequest(load, 60_000)

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-4">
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
        <Details data={state.data} />
      )}
    </div>
  )
}

function Details({ data }: { data: Loaded }) {
  const video: Video | undefined = data.list.videos[0]
  if (!video) {
    return <p className="rounded-lg border bg-card p-5 text-muted-foreground">This video is not in ViewFlare.</p>
  }
  const channel = video.channel_id
  const studio = data.list.channels.flatMap((item) => item.accounts).find((account) => account.id === video.account_id)?.google
  const retention = data.retention?.channels.find((item) => item.id === channel)
  const traffic = data.traffic?.channels.find((item) => item.id === channel)
  const search = data.search?.channels.find((item) => item.id === channel)
  const comments = data.comments?.channels.find((item) => item.id === channel)
  const curve = retention?.enabled ? retention.videos[String(video.id)] : null
  const views = traffic?.enabled ? (traffic.videos[String(video.id)] ?? []) : []
  const reach = traffic?.enabled ? data.reach : null
  const rated = !!reach && reach[video.is_short ? 'shorts' : 'long'].sources.length > 0
  const terms = search?.enabled ? (search.videos[String(video.id)] ?? []) : []
  const changes = data.changes?.channels.find((item) => item.id === channel)?.changes ?? []

  // What is missing is said once, in one line, instead of an empty box per section.
  const connected = !!studio?.connected && !studio.needs_reconnect
  // A part switched off in Settings, or that could not be read, is not "nothing yet".
  const absent = [
    connected && retention?.enabled && !curve && 'retention',
    connected && traffic?.enabled && views.length === 0 && !rated && 'traffic sources',
    connected && search?.enabled && terms.length === 0 && 'search terms',
    data.changes && changes.length === 0 && 'title or thumbnail changes',
    comments?.enabled && !comments.total && 'comments to answer',
  ].filter(Boolean)
  const off = [
    retention?.enabled === false && 'retention',
    traffic?.enabled === false && 'traffic sources',
    search?.enabled === false && 'search terms',
    comments?.enabled === false && 'comments',
  ].filter(Boolean)
  const failed = [data.retention, data.traffic, data.reach, data.search, data.changes, data.comments].includes(null)
  const figures = video.studio

  return (
    <article aria-labelledby="video-title" className="flex flex-col gap-8">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <div className="w-full max-w-sm shrink-0 sm:w-64">
          <Thumbnail video={video} />
        </div>
        <div className="flex min-w-0 flex-col items-start gap-2">
          <h2 id="video-title" className="text-lg font-semibold break-words text-balance">
            {video.title}
          </h2>
          <p className="text-sm text-muted-foreground">
            <ChannelLink id={video.channel_id} name={video.channel_name} className="font-semibold text-foreground" />
            {' · '}
            <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
            {video.is_short && ' · Short'}
            {' · '}
            <a href={video.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline-offset-2 hover:underline">
              YouTube
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </a>
          </p>
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Verdict verdict={video.verdict} />
            <span aria-hidden="true">{video.verdict.reason}</span>
          </p>
        </div>
      </div>

      <dl className="flex flex-wrap gap-x-10 gap-y-4 border-y py-4 tabular-nums">
        <Figure label="Views">{count(video.views, 'Hidden')}</Figure>
        <Figure label="Last 24h">
          <span className="flex items-center gap-2">
            {video.views_24h === null ? <Missing /> : gains.format(video.views_24h)}
            <Trend points={video.trend} />
          </span>
        </Figure>
        {/* A Short's rate only counts thumbnails met outside the feed. */}
        <Figure label={video.is_short ? 'Click rate outside the feed' : 'Click rate'}>{figures?.ctr == null ? <Missing /> : rate(figures.ctr)}</Figure>
        <Figure label="Watched">
          {figures?.avg_view_percentage == null ? <Missing /> : percents.format(figures.avg_view_percentage / 100)}
          {figures?.avg_view_seconds != null && (
            <span className="ml-1.5 text-sm font-normal text-muted-foreground">{duration(Math.round(figures.avg_view_seconds))}</span>
          )}
        </Figure>
        <Figure label="New subs">{figures?.subscribers_gained == null ? <Missing /> : gains.format(figures.subscribers_gained)}</Figure>
        <Figure label="Likes">{count(video.likes, 'Hidden')}</Figure>
        <Figure label="Comments">{count(video.comments, 'Off')}</Figure>
      </dl>

      {curve && (
        <Section title="Where viewers leave">
          <Retention curve={curve} seconds={curve.duration_seconds ?? video.duration_seconds} />
        </Section>
      )}
      {(views.length > 0 || rated) && (
        <Section title="Where views come from">
          <TrafficSources views={views} reach={reach} short={video.is_short} />
        </Section>
      )}
      {terms.length > 0 && (
        <Section title="Searches that bring viewers">
          <SearchTerms terms={terms} />
        </Section>
      )}
      {changes.length > 0 && (
        <Section title="Title and thumbnail changes">
          <ChangeLog changes={changes} />
        </Section>
      )}
      {!!comments?.total && (
        <Section title={`Comments to answer (${comments.total})`}>
          <ul className="overflow-hidden rounded-lg border bg-card">
            {comments.comments.map((comment) => (
              <CommentRow key={comment.id} comment={comment} onVideoPage />
            ))}
          </ul>
          {comments.total > comments.comments.length && (
            <p className="text-sm text-muted-foreground">And {comments.total - comments.comments.length} more.</p>
          )}
        </Section>
      )}

      <p className="text-sm text-muted-foreground">
        {!connected && (
          <>
            {studio?.needs_reconnect ? 'Google needs to be connected again' : 'Connect Google'} in{' '}
            <a href={appHref('#/settings?section=connections')} className="underline underline-offset-2 hover:text-foreground">
              Settings
            </a>{' '}
            to see click rate, retention, traffic sources and searches.{' '}
          </>
        )}
        {absent.length > 0 && `Nothing yet for: ${absent.join(', ')}. `}
        {off.length > 0 && `Turned off in Settings: ${off.join(', ')}. `}
        {failed && "Some parts couldn't be read; they are tried again in a minute."}
      </p>
    </article>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <h3 className="text-lg font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-lg font-semibold">{children}</dd>
    </div>
  )
}
