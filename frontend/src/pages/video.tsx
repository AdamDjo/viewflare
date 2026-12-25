import { useCallback, useEffect, type ReactNode } from 'react'
import { ExternalLink } from 'lucide-react'

import { ChangeLog } from '@/components/change-log'
import { ChannelLink } from '@/components/channel-link'
import { CommentRow } from '@/components/comment-row'
import { PageTabs } from '@/components/page-tabs'
import { Retention } from '@/components/retention-curve'
import { SearchTerms } from '@/components/search-terms'
import { TrafficSources } from '@/components/traffic-sources'
import { Skeleton } from '@/components/ui/skeleton'
import { Missing, Thumbnail, Verdict } from '@/components/video-figures'
import { api, type Video } from '@/lib/api'
import { cn } from '@/lib/utils'
import { appHref } from '@/lib/filter'
import { count, dates, duration, gains, numbers, percents, PLATFORM_LABELS, postKind, rate } from '@/lib/format'
import { videoId } from '@/lib/routes'
import { onSetupSignal } from '@/lib/setup-events'
import { studioGap } from '@/lib/studio'
import { useRequest } from '@/lib/use-request'
import { ApiError } from '@/pages/overview'

// A tab is the same page: its history entry keeps where the video was opened from, so the
// breadcrumb still leads back there rather than to the tab before.
let opened: { video?: number; from: string } = { from: '' }
function keepOrigin() {
  const video = videoId(window.location.hash)
  const entry = history.state?.viewflare
  if (!entry) return
  if (video !== undefined && video === opened.video) {
    history.replaceState({ ...history.state, viewflare: { ...entry, from: opened.from } }, '')
  } else opened = { video, from: entry.from }
}
window.addEventListener('hashchange', keepOrigin)
keepOrigin()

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

/** One video: how it does and its key figures, then one tab per thing that explains them. */
export function VideoPage({ id }: { id: number }) {
  const load = useCallback((signal: AbortSignal) => loadVideo(id, signal), [id])
  const { state, reload, refresh } = useRequest(load, 60_000)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">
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

const UNREAD = "Couldn't be read; it is tried again in a minute."

function Details({ data }: { data: Loaded }) {
  const video: Video | undefined = data.list.videos[0]
  if (!video) {
    return <p className="frame p-5 text-muted-foreground">This video is not in ViewFlare.</p>
  }
  if (video.platform !== 'youtube') return <Post video={video} />
  const channel = video.channel_id
  const google = data.list.channels.flatMap((item) => item.accounts).find((account) => account.id === video.account_id)?.google
  const retention = data.retention?.channels.find((item) => item.id === channel)
  const traffic = data.traffic?.channels.find((item) => item.id === channel)
  const search = data.search?.channels.find((item) => item.id === channel)
  const comments = data.comments?.channels.find((item) => item.id === channel)
  // Channels with the change log off are left out of the answer.
  const changeLog = data.changes?.channels.find((item) => item.id === channel)
  const curve = retention?.enabled ? retention.videos[String(video.id)] : null
  const views = traffic?.enabled ? (traffic.videos[String(video.id)] ?? []) : []
  const reach = traffic?.enabled ? data.reach : null
  const rated = !!reach && reach[video.is_short ? 'shorts' : 'long'].sources.length > 0
  const terms = search?.enabled ? (search.videos[String(video.id)] ?? []) : []
  const connected = !!google?.connected && !google.needs_reconnect
  const gap = studioGap(video, google)
  const figures = video.studio
  const { verdict } = video

  /** The one line of a tab with nothing to show: off, not read, or what is missing and when it comes. */
  const nothing = (what: string, read: boolean, enabled: boolean | undefined, coming: string) => (
    <Quiet>
      {!read ? UNREAD : enabled === false ? `${what} is turned off for this channel in Settings.` : coming}
      {(enabled === false || !connected) && read && (
        <>
          {' '}
          <a
            href={appHref(`#/settings${enabled === false ? '' : '?section=connections'}`)}
            className="underline underline-offset-2 hover:text-foreground"
          >
            Open Settings
          </a>
        </>
      )}
    </Quiet>
  )

  const retentionTab = curve ? (
    <Retention curve={curve} seconds={curve.duration_seconds ?? video.duration_seconds} compared={verdict !== null} />
  ) : (
    nothing('Retention', data.retention !== null, retention?.enabled, connected ? `No retention curve yet. ${gap}` : `No retention curve. ${gap}`)
  )

  const trafficTab =
    views.length > 0 || rated || terms.length > 0 ? (
      <div className="grid items-start gap-8 lg:grid-cols-[3fr_2fr]">
        <Section title="Where views come from">
          {views.length > 0 || rated ? (
            <TrafficSources views={views} reach={reach} short={video.is_short} />
          ) : (
            nothing('Traffic sources', data.traffic !== null, traffic?.enabled, `No sources yet. ${gap}`)
          )}
        </Section>
        <Section title="Searches that bring viewers">
          {terms.length > 0 ? (
            <SearchTerms terms={terms} />
          ) : (
            nothing('Search terms', data.search !== null, search?.enabled, `No search term yet. ${gap}`)
          )}
        </Section>
      </div>
    ) : (
      nothing(
        'Traffic sources',
        data.traffic !== null && data.search !== null,
        traffic?.enabled === false && search?.enabled === false ? false : undefined,
        `No traffic source or search term yet. ${gap}`,
      )
    )

  const changesTab = changeLog?.changes.length ? (
    <ChangeLog changes={changeLog.changes} />
  ) : (
    <Quiet>
      {data.changes === null
        ? UNREAD
        : changeLog
          ? 'No title or thumbnail change seen since ViewFlare follows this video.'
          : 'The change log is turned off for this channel in Settings.'}
    </Quiet>
  )

  const commentsTab = comments?.total ? (
    <ul className="frame overflow-hidden">
      {comments.comments.map((comment) => (
        <CommentRow key={comment.id} comment={comment} onVideoPage />
      ))}
    </ul>
  ) : (
    <Quiet>
      {data.comments === null
        ? UNREAD
        : comments?.enabled === false
          ? 'Comments are turned off for this channel in Settings.'
          : 'No comment waiting for an answer.'}
    </Quiet>
  )

  return (
    <article aria-labelledby="video-title" className="flex flex-col gap-6">
      <Heading video={video} />

      <dl
        className={cn(
          'grid grid-cols-2 gap-x-6 gap-y-4 frame px-5 py-4 tabular-nums shadow-[4px_4px_0_var(--pop)] sm:grid-cols-4',
          video.views_24h === null ? 'lg:grid-cols-6' : 'lg:grid-cols-7',
        )}
      >
        <Figure label="Views">{count(video.views, 'Hidden')}</Figure>
        {video.views_24h !== null && <Figure label="Last 24h">{gains.format(video.views_24h)}</Figure>}
        {/* A Short's rate only counts thumbnails met outside the feed. */}
        <Figure label="CTR" note={video.is_short ? 'outside the feed' : undefined}>
          {figures?.ctr == null ? <Missing why={gap} /> : rate(figures.ctr)}
        </Figure>
        <Figure
          label="Watched"
          note={figures?.avg_view_seconds != null ? `${duration(Math.round(figures.avg_view_seconds))} on average` : undefined}
        >
          {figures?.avg_view_percentage == null ? <Missing why={gap} /> : percents.format(figures.avg_view_percentage / 100)}
        </Figure>
        <Figure label="Likes">{count(video.likes, 'Hidden')}</Figure>
        <Figure label="Comments">{count(video.comments, 'Off')}</Figure>
        <Figure label="New subs">{figures?.subscribers_gained == null ? <Missing why={gap} /> : gains.format(figures.subscribers_gained)}</Figure>
      </dl>

      {/* Four tabs share a narrow phone: less room around each name. */}
      <div className="[&_[data-slot=tabs-trigger]]:px-2 sm:[&_[data-slot=tabs-trigger]]:px-4">
        <PageTabs
          label="About this video"
          tabs={[
            { id: 'retention', label: 'Retention', content: retentionTab },
            { id: 'traffic', label: 'Traffic', content: trafficTab },
            { id: 'changes', label: 'Changes', content: changesTab },
            { id: 'comments', label: 'Comments', count: comments?.total, content: commentsTab },
          ]}
        />
      </div>
    </article>
  )
}

/** The thumbnail, the title, where it was published and how it does. */
function Heading({ video }: { video: Video }) {
  const { verdict } = video
  const link = PLATFORM_LABELS[video.platform]
  return (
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
          {video.platform === 'youtube' ? video.is_short && ' · Short' : ` · ${postKind(video)}`}
          {video.url && (
            <>
              {' · '}
              <a href={video.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline-offset-2 hover:underline">
                {video.platform === 'youtube' ? link : `Open on ${link}`}
                <ExternalLink className="size-3.5" aria-hidden="true" />
              </a>
            </>
          )}
        </p>
        {verdict ? (
          <div className="mt-1 flex flex-col items-start gap-1">
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <Verdict verdict={verdict} />
              <span aria-hidden="true" className="font-semibold">
                {verdict.reason}
              </span>
            </p>
            {verdict.number && <p className="text-sm text-muted-foreground tabular-nums">{verdict.number}</p>}
            {verdict.step && <p>{verdict.step}</p>}
          </div>
        ) : (
          <p className="mt-1 text-muted-foreground">Channel off</p>
        )}
      </div>
    </div>
  )
}

/** An Instagram or TikTok post: the figures its network gives, over its whole life. */
function Post({ video }: { video: Video }) {
  const figures = [
    ['Views', video.views],
    ['Reach', video.reach],
    ['Likes', video.likes],
    ['Comments', video.comments],
    ['Shares', video.shares],
    ['Saves', video.saves],
  ] as const
  return (
    <article aria-labelledby="video-title" className="flex flex-col gap-6">
      <Heading video={video} />
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 frame px-5 py-4 tabular-nums shadow-[4px_4px_0_var(--pop)] sm:grid-cols-4 lg:grid-cols-[repeat(auto-fit,minmax(8rem,1fr))]">
        {figures.map(
          ([label, value]) =>
            value !== null && (
              <Figure key={label} label={label}>
                {numbers.format(value)}
              </Figure>
            ),
        )}
        {video.avg_watch_seconds !== null && (
          <Figure label="Average watch">{duration(Math.round(video.avg_watch_seconds))}</Figure>
        )}
      </dl>
    </article>
  )
}

function Quiet({ children }: { children: ReactNode }) {
  return <p className="text-muted-foreground">{children}</p>
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3">
      <h3 className="font-heading text-2xl leading-none font-extrabold uppercase">{title}</h3>
      {children}
    </section>
  )
}

function Figure({ label, note, children }: { label: string; note?: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-lg font-semibold">{children}</dd>
      {note && <dd className="text-xs text-muted-foreground">{note}</dd>}
    </div>
  )
}
