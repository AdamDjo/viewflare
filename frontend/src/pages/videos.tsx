import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  LoaderCircle,
  RefreshCw,
  Search,
  TrendingUp,
  TriangleAlert,
} from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Score, Studio, Thumbnail, Trend, Unknown } from '@/components/video-figures'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  api,
  type AutoRefresh,
  type Video,
  type VideoAccount,
  type VideoList,
  type VideoQuery,
  type VideoSort,
} from '@/lib/api'
import { appHref, type Filter } from '@/lib/filter'
import { count, dates, duration, gains, numbers, scores } from '@/lib/format'
import { SearchTerms } from '@/pages/search-terms'
import { useRequest } from '@/lib/use-request'
import { ApiError } from '@/pages/overview'
import { RetentionCurves } from '@/pages/retention'
import { ChangeLog } from '@/pages/change-log'
import { TrafficSources } from '@/pages/traffic-sources'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000

const FORMATS: { value: NonNullable<VideoQuery['format']>; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'long', label: 'Videos' },
  { value: 'short', label: 'Shorts' },
]

type LocalQuery = Pick<Required<VideoQuery>, 'q' | 'format' | 'sort' | 'order' | 'page'>
type Query = LocalQuery & { channel_id?: number; period: NonNullable<VideoQuery['period']> }

const DEFAULT_LOCAL: LocalQuery = { q: '', format: 'all', sort: 'published', order: 'desc', page: 1 }
// Kept while the app is open, so Back from a video finds the same table.
let remembered = { filter: '', local: DEFAULT_LOCAL }

export function VideosPage({ filter }: { filter: Filter }) {
  const { channel, period } = filter
  const filterKey = `${channel ?? ''}-${period}`
  const [stored, setStored] = useState(() => remembered)
  // Another channel or period starts again at the first page.
  const local = stored.filter === filterKey ? stored.local : { ...stored.local, page: 1 }
  const { q, format, sort, order, page } = local
  const query: Query = useMemo(
    () => ({ q, format, sort, order, page, channel_id: channel, period: `${period}d` as Query['period'] }),
    [q, format, sort, order, page, channel, period],
  )
  useEffect(() => {
    remembered = { filter: filterKey, local: { q, format, sort, order, page } }
  }, [filterKey, q, format, sort, order, page])
  const load = useCallback((signal: AbortSignal) => api.videos(query, signal), [query])
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  const [refreshing, setRefreshing] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  /** Change filters; any change but a page turn goes back to the first page. */
  const update = useCallback(
    (change: Partial<LocalQuery>) => {
      setStored((current) => ({ filter: filterKey, local: { ...current.local, page: 1, ...change } }))
    },
    [filterKey],
  )

  const refreshVideos = useCallback(async () => {
    setRefreshing(true)
    setFailure(null)
    try {
      await api.refreshVideos()
      refresh()
    } catch (caught) {
      setFailure(caught instanceof Error ? caught.message : String(caught))
    } finally {
      setRefreshing(false)
    }
  }, [refresh])

  if (state.status === 'loading') return <VideosSkeleton />
  if (state.status === 'error') return <ApiError onRetry={reload} />
  const list = state.data
  if (list.channels.length === 0) return <NoYouTubeChannel />

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
      <div className="flex flex-col gap-2">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <AutoRefreshStatus status={list.auto_refresh} />
          <Button className="shrink-0 self-start sm:self-auto" onClick={refreshVideos} disabled={refreshing}>
            {refreshing ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}
            {refreshing ? 'Refreshing…' : 'Refresh videos'}
          </Button>
        </div>
        {failure && <ErrorNote>{failure}</ErrorNote>}
        <RefreshDetails list={list} channel={channel} />
      </div>

      <Filters query={query} onChange={update} />
      <VideoTable list={list} query={query} onSort={(sort, order) => update({ sort, order })} />
      <Pager list={list} onPage={(next) => update({ page: next })} />
      <TrafficSources videos={list.videos} channelId={query.channel_id} />
      <ChangeLog channelId={query.channel_id} />
      <RetentionCurves videos={list.videos} />
      {list.total > 0 && (
        <Disclosure summary="How Last 24h, Trend, Rising and Score work">
          <HistoryNotes />
        </Disclosure>
      )}
      <SearchTerms videos={list.videos} channelId={query.channel_id} />
    </div>
  )
}

/** Each account's last refresh and the quota, folded away; an account needing attention stays in view. */
function RefreshDetails({ list, channel }: { list: VideoList; channel?: number }) {
  const accounts = list.channels
    .filter((item) => channel === undefined || item.id === channel)
    .flatMap((item) => item.accounts.map((account) => ({ name: item.name, account })))
  const needsAttention = ({ account }: { account: VideoAccount }) =>
    account.videos_error !== null || account.videos_synced_at === null
  const lines = (shown: typeof accounts) =>
    shown.map(({ name, account }) => <SyncStatus key={account.id} name={name} account={account} />)
  return (
    <>
      {lines(accounts.filter(needsAttention))}
      <Disclosure summary="Channels and quota">
        {lines(accounts.filter((entry) => !needsAttention(entry)))}
        <p className="tabular-nums">
          YouTube quota today: {numbers.format(list.quota.used)} of {numbers.format(list.quota.limit)}
        </p>
      </Disclosure>
    </>
  )
}

/** A line that opens on request, for what is not needed at every visit. */
function Disclosure({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className="group text-sm text-muted-foreground">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded-sm font-medium hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden="true" />
        {summary}
      </summary>
      <div className="flex flex-col gap-1 pt-2 pl-5">{children}</div>
    </details>
  )
}

function SyncStatus({ name, account }: { name: string; account: VideoAccount }) {
  const label = <span className="font-semibold text-foreground">{name}</span>
  if (account.videos_error) {
    return (
      <ErrorNote>
        {label}: couldn't refresh: {account.videos_error.replace(/\.$/, '')}.
        {account.videos_synced_at && ` Showing stats from ${since(account.videos_synced_at)}.`}
      </ErrorNote>
    )
  }
  const count = account.video_count
  return (
    <p className="text-sm text-muted-foreground tabular-nums">
      {label}:{' '}
      {account.videos_synced_at
        ? `${numbers.format(count)} ${count === 1 ? 'video' : 'videos'}, updated ${since(account.videos_synced_at)}`
        : 'not fetched yet. Refresh videos to load them.'}
    </p>
  )
}

/** When ViewFlare last refreshed on its own, how it went, and when it will again. */
function AutoRefreshStatus({ status }: { status: AutoRefresh }) {
  const run = status.last_run
  const upcoming = nextRun(status.next_run_at)
  const label = <span className="font-semibold text-foreground">Automatic refresh</span>
  if (!status.enabled) {
    return (
      <p className="text-sm text-muted-foreground">
        {label} is off. {status.off_reason}
      </p>
    )
  }
  if (run?.ok === false) {
    return (
      <ErrorNote>
        {label} failed {since(run.finished_at ?? run.started_at)}: {run.message} {upcoming}
      </ErrorNote>
    )
  }
  return (
    <p className="text-sm text-muted-foreground tabular-nums">
      {label}:{' '}
      {!run
        ? 'hourly while ViewFlare runs. The first one starts in a moment.'
        : run.finished_at === null
          ? 'running now…'
          : `last run ${since(run.finished_at)}. ${run.message} ${upcoming}`}
    </p>
  )
}

function nextRun(iso: string | null) {
  return iso && Date.parse(iso) - Date.now() > 60_000 ? `Next one ${since(iso)}.` : 'Next one in a moment.'
}

/** What each history figure means, and how much history it needs before it shows. */
function HistoryNotes() {
  const notes = [
    ['Last 24h', 'views gained in the day before the last refresh. Needs a day of history, except for videos released within that day.'],
    ['Trend', 'views over the last 7 days. Needs 3 hours of history.'],
    ['Rising', 'the last 24 hours brought at least twice the usual daily views, and 25 or more. Needs a day of history on a video at least 2 days old.'],
    ['Score', "views against the typical (median) video of the same channel and type, Short or long, at the same age. Needs 3 of them tracked at that age, which can take days or weeks."],
  ]
  return (
    <dl className="flex max-w-[80ch] flex-col gap-1">
      {notes.map(([term, text]) => (
        <div key={term}>
          <dt className="inline font-semibold text-foreground">{term}</dt>
          <dd className="inline">: {text}</dd>
        </div>
      ))}
      <div>
        <dt className="sr-only">When figures hide</dt>
        <dd>
          ViewFlare adds to the history every hour while it runs. Last 24h and Rising hide when the last refresh
          is more than 6 hours old.
        </dd>
      </div>
    </dl>
  )
}

function Filters({ query, onChange }: { query: Query; onChange: (change: Partial<LocalQuery>) => void }) {
  // Search as you type, once typing pauses.
  const [text, setText] = useState(query.q)
  useEffect(() => {
    if (text === query.q) return
    const timer = window.setTimeout(() => onChange({ q: text }), 300)
    return () => window.clearTimeout(timer)
  }, [text, query.q, onChange])

  return (
    <div className="flex flex-col gap-3 border-y border-border py-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <Input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Search titles"
            aria-label="Search video titles"
            className="pl-8"
          />
        </div>
        <Toggles label="Type" options={FORMATS} value={query.format} onChange={(format) => onChange({ format })} />
      </div>
    </div>
  )
}

/** A row of buttons where one is pressed, like tabs for a filter. */
function Toggles<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { value: T; label: string }[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-1">
      <span className="mr-1 text-sm text-muted-foreground">{label}</span>
      {options.map((option) => (
        <Button
          key={String(option.value)}
          size="sm"
          variant={option.value === value ? 'default' : 'ghost'}
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </div>
  )
}

/** The columns after the title; those without `sort` can't be sorted. */
const COLUMNS: { sort?: VideoSort; label: string; numeric: boolean }[] = [
  { sort: 'published', label: 'Released', numeric: false },
  { sort: 'views', label: 'Views', numeric: true },
  { sort: 'views_24h', label: 'Last 24h', numeric: true },
  { label: 'Trend', numeric: false },
  { label: 'Score', numeric: true },
  { sort: 'likes', label: 'Likes', numeric: true },
  { sort: 'comments', label: 'Comments', numeric: true },
  { label: 'Click rate', numeric: true },
  { label: 'Avg. watched', numeric: true },
  { label: 'New subs', numeric: true },
]

function VideoTable({
  list,
  query,
  onSort,
}: {
  list: VideoList
  query: Query
  onSort: (sort: VideoSort, order: 'desc' | 'asc') => void
}) {
  if (list.videos.length === 0) {
    return (
      <p className="py-10 text-center text-muted-foreground">
        {list.total === 0 && !query.q && query.format === 'all'
          ? `No video released in the last ${query.period.replace('d', '')} days.`
          : 'No video matches these filters.'}
      </p>
    )
  }
  const showChannel = query.channel_id === undefined && list.channels.length > 1
  const connected = new Set(
    list.channels.flatMap((channel) => channel.accounts.filter((a) => a.google.connected).map((a) => a.id)),
  )
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[74rem] text-sm tabular-nums">
        <caption className="sr-only">Videos, {sortLabel(query)}</caption>
        <thead>
          <tr className="border-b border-border text-muted-foreground">
            <th scope="col" className="py-2 pr-4 text-left font-medium">
              Video
            </th>
            {COLUMNS.map((column) => {
              const { sort } = column
              const align = column.numeric ? 'pr-3 text-right' : 'pr-4 text-left'
              if (!sort) {
                return (
                  <th key={column.label} scope="col" className={`py-1 font-medium ${align}`}>
                    {column.label}
                  </th>
                )
              }
              const active = query.sort === sort
              const Arrow = query.order === 'desc' ? ArrowDown : ArrowUp
              return (
                <th
                  key={column.label}
                  scope="col"
                  aria-sort={active ? (query.order === 'desc' ? 'descending' : 'ascending') : 'none'}
                  className={`py-1 font-medium whitespace-nowrap last:pr-0 last:*:mr-0 ${align}`}
                >
                  <Button
                    variant="ghost"
                    size="sm"
                    className={`-mx-2 ${active ? 'text-foreground' : ''}`}
                    onClick={() => onSort(sort, active && query.order === 'desc' ? 'asc' : 'desc')}
                  >
                    {column.label}
                    {active && <Arrow aria-hidden="true" />}
                  </Button>
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {list.videos.map((video) => (
            <VideoRow key={video.id} video={video} showChannel={showChannel} connected={connected.has(video.account_id)} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function VideoRow({ video, showChannel, connected }: { video: Video; showChannel: boolean; connected: boolean }) {
  const page = appHref(`#/videos/${video.id}`)
  return (
    <tr className="border-b border-border last:border-b-0">
      <td className="py-2 pr-4">
        <div className="group flex items-center gap-3">
          {/* The title is the link for keyboard and screen readers; this one is for the pointer. */}
          <a href={page} tabIndex={-1} aria-hidden="true" className="w-28 shrink-0">
            <Thumbnail video={video} />
          </a>
          <span className="flex min-w-0 flex-col items-start gap-0.5">
            <a
              href={page}
              className="line-clamp-2 rounded-sm font-medium text-pretty group-hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              {video.title}
            </a>
            {(showChannel || video.is_short) && (
              <span className="text-xs text-muted-foreground">
                {showChannel && <ChannelLink id={video.channel_id} name={video.channel_name} />}
                {showChannel && video.is_short && ' · '}
                {video.is_short && 'Short'}
              </span>
            )}
          </span>
        </div>
      </td>
      <td className="py-2 pr-4 whitespace-nowrap text-muted-foreground">
        <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
      </td>
      <td className="py-2 pr-3 text-right">{count(video.views, 'Hidden')}</td>
      <td className="py-2 pr-3 text-right whitespace-nowrap">
        {video.views_24h === null ? <Unknown reason="Not enough history yet" /> : gains.format(video.views_24h)}
        {video.rising && (
          <span className="flex items-center justify-end gap-1 text-xs font-semibold text-rising">
            <TrendingUp className="size-3.5" aria-hidden="true" />
            Rising
          </span>
        )}
      </td>
      <td className="py-2 pr-4">
        <Trend points={video.trend} />
      </td>
      <td className="py-2 pr-3 text-right whitespace-nowrap">
        <Score video={video} />
      </td>
      <td className="py-2 pr-3 text-right">{count(video.likes, 'Hidden')}</td>
      <td className="py-2 pr-3 text-right">{count(video.comments, 'Off')}</td>
      <td className="py-2 pr-3 text-right">
        <Studio value={video.studio?.ctr} connected={connected} format={(v) => `${scores.format(v * 100)}%`} />
      </td>
      <td className="py-2 pr-3 text-right">
        <Studio value={video.studio?.avg_view_seconds} connected={connected} format={(v) => duration(Math.round(v))} />
      </td>
      <td className="py-2 text-right">
        <Studio value={video.studio?.subscribers_gained} connected={connected} format={(v) => gains.format(v)} />
      </td>
    </tr>
  )
}

function Pager({ list, onPage }: { list: VideoList; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(list.total / list.per_page))
  if (list.total === 0) return null
  const first = (list.page - 1) * list.per_page + 1
  const last = Math.min(list.page * list.per_page, list.total)
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-3 text-sm text-muted-foreground tabular-nums">
      <p>
        {numbers.format(first)}–{numbers.format(last)} of {numbers.format(list.total)}
      </p>
      {pages > 1 && (
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" disabled={list.page <= 1} onClick={() => onPage(list.page - 1)}>
            <ChevronLeft />
            Previous
          </Button>
          <span>
            Page {numbers.format(list.page)} of {numbers.format(pages)}
          </span>
          <Button variant="outline" size="sm" disabled={list.page >= pages} onClick={() => onPage(list.page + 1)}>
            Next
            <ChevronRight />
          </Button>
        </div>
      )}
    </nav>
  )
}

function sortLabel(query: Query) {
  const column = COLUMNS.find((c) => c.sort === query.sort)?.label.toLowerCase()
  return `sorted by ${column}, ${query.order === 'desc' ? 'highest or newest first' : 'lowest or oldest first'}`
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
          <a href={appHref('#/settings')}>Add a channel</a>
        </Button>
      </div>
    </section>
  )
}

function VideosSkeleton() {
  return (
    <div role="status" aria-label="Loading videos" className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <Skeleton className="h-10 w-2/3" />
      {Array.from({ length: 8 }, (_, index) => (
        <Skeleton key={index} className="h-16" />
      ))}
    </div>
  )
}
