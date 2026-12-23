import { useCallback, useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Clapperboard, LoaderCircle, RefreshCw, Search, TriangleAlert } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Missing, Thumbnail, Trend, Verdict } from '@/components/video-figures'
import {
  api,
  type Video,
  type VideoAccount,
  type VideoList,
  type VideoQuery,
  type VideoShow,
  type VideoSort,
} from '@/lib/api'
import { appHref, type Filter } from '@/lib/filter'
import { count, dates, gains, numbers, percents, rate } from '@/lib/format'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { ApiError } from '@/pages/overview'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000

const CHIPS: { value: Exclude<VideoShow, 'all'>; label: string }[] = [
  { value: 'look', label: 'Needs a look' },
  { value: 'rising', label: 'Rising' },
  { value: 'short', label: 'Shorts' },
  { value: 'long', label: 'Long' },
]

type LocalQuery = Pick<Required<VideoQuery>, 'q' | 'show' | 'sort' | 'order' | 'page'>
type Query = LocalQuery & { channel_id?: number; period: NonNullable<VideoQuery['period']> }

const DEFAULT_LOCAL: LocalQuery = { q: '', show: 'all', sort: 'published', order: 'desc', page: 1 }
// Kept while the app is open, so Back from a video finds the same table.
let remembered = { filter: '', local: DEFAULT_LOCAL }

export function VideosPage({ filter }: { filter: Filter }) {
  const { channel, period } = filter
  const filterKey = `${channel ?? ''}-${period}`
  const [stored, setStored] = useState(() => remembered)
  // Another channel or period starts again at the first page.
  const local = stored.filter === filterKey ? stored.local : { ...stored.local, page: 1 }
  const { q, show, sort, order, page } = local
  const query: Query = useMemo(
    () => ({ q, show, sort, order, page, channel_id: channel, period: `${period}d` as Query['period'] }),
    [q, show, sort, order, page, channel, period],
  )
  useEffect(() => {
    remembered = { filter: filterKey, local: { q, show, sort, order, page } }
  }, [filterKey, q, show, sort, order, page])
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
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4">
      <RefreshBar list={list} channel={channel} failure={failure} refreshing={refreshing} onRefresh={refreshVideos} />
      <Filters query={query} chips={list.chips} onChange={update} />
      <VideoTable list={list} query={query} onSort={(sort, order) => update({ sort, order })} />
      <Pager list={list} onPage={(next) => update({ page: next })} />
    </div>
  )
}

/**
 * How fresh the figures are, in one short line next to the button that renews them. What went
 * wrong, each account and the quota open on request.
 */
function RefreshBar({
  list,
  channel,
  failure,
  refreshing,
  onRefresh,
}: {
  list: VideoList
  channel?: number
  failure: string | null
  refreshing: boolean
  onRefresh: () => void
}) {
  const [open, setOpen] = useState(false)
  const accounts = list.channels
    .filter((item) => channel === undefined || item.id === channel)
    .flatMap((item) => item.accounts.map((account) => ({ name: item.name, account })))
  const status = list.auto_refresh
  const run = status.last_run
  const reconnect = accounts.some(({ account }) => account.google.needs_reconnect)
  const failed =
    failure !== null ||
    run?.ok === false ||
    /failed:/.test(run?.message ?? '') ||
    accounts.some(({ account }) => account.videos_error !== null)
  const synced = accounts.flatMap(({ account }) => account.videos_synced_at ?? []).sort()
  const summary = failure
    ? "The refresh didn't work."
    : failed
      ? "Some figures couldn't be updated."
      : reconnect
        ? 'Google needs to be connected again.'
        : run && run.finished_at === null
          ? 'Refreshing…'
          : synced.length === 0
            ? 'Not fetched yet.'
            : `Updated ${since(synced[synced.length - 1])}${status.enabled ? '' : ', automatic refresh off'}.`
  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p
          role={failed ? 'alert' : undefined}
          className={cn('flex items-center gap-2 tabular-nums', failed || reconnect ? 'text-destructive' : 'text-muted-foreground')}
        >
          {(failed || reconnect) && <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />}
          {summary}
        </p>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((current) => !current)}
          className="rounded-sm text-muted-foreground underline underline-offset-2 hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          Details
        </button>
        <div className="ml-auto flex items-center gap-2">
          {reconnect && (
            <Button asChild variant="outline">
              <a href={appHref('#/settings?section=connections')}>Open Settings</a>
            </Button>
          )}
          <Button onClick={onRefresh} disabled={refreshing}>
            {refreshing ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}
            {refreshing ? 'Refreshing…' : 'Refresh videos'}
          </Button>
        </div>
      </div>
      {open && (
        <div className="flex flex-col gap-1 rounded-lg border bg-card p-4 break-words text-muted-foreground tabular-nums">
          {failure && <p>{failure}</p>}
          <p>
            {!status.enabled
              ? `Automatic refresh is off. ${status.off_reason}`
              : !run
                ? 'Automatic refresh: hourly while ViewFlare runs.'
                : run.finished_at === null
                  ? 'Automatic refresh: running now.'
                  : `Automatic refresh ${since(run.finished_at)}: ${run.message} ${nextRun(status.next_run_at)}`}
          </p>
          {accounts.map(({ name, account }) => (
            <SyncStatus key={account.id} name={name} account={account} />
          ))}
          <p>
            YouTube quota today: {numbers.format(list.quota.used)} of {numbers.format(list.quota.limit)}
          </p>
        </div>
      )}
    </div>
  )
}

function SyncStatus({ name, account }: { name: string; account: VideoAccount }) {
  const videos = `${numbers.format(account.video_count)} ${account.video_count === 1 ? 'video' : 'videos'}`
  const updated = account.videos_synced_at ? `${videos}, updated ${since(account.videos_synced_at)}.` : 'not fetched yet.'
  return (
    <p>
      <span className="font-semibold text-foreground">{name}</span>: {account.videos_error && `${account.videos_error.replace(/\.$/, '')}. `}
      {updated}
    </p>
  )
}

function nextRun(iso: string | null) {
  return iso && Date.parse(iso) - Date.now() > 60_000 ? `Next one ${since(iso)}.` : 'Next one in a moment.'
}

function Filters({
  query,
  chips,
  onChange,
}: {
  query: Query
  chips: VideoList['chips']
  onChange: (change: Partial<LocalQuery>) => void
}) {
  // Search as you type, once typing pauses.
  const [text, setText] = useState(query.q)
  useEffect(() => {
    if (text === query.q) return
    const timer = window.setTimeout(() => onChange({ q: text }), 300)
    return () => window.clearTimeout(timer)
  }, [text, query.q, onChange])

  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-y border-border py-3">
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
      {/* Pressing the pressed chip again shows every video. */}
      <div role="group" aria-label="Show only" className="flex flex-wrap items-center gap-1">
        {CHIPS.map((chip) => {
          const pressed = query.show === chip.value
          return (
            <Button
              key={chip.value}
              size="sm"
              variant={pressed ? 'default' : 'ghost'}
              aria-pressed={pressed}
              onClick={() => onChange({ show: pressed ? 'all' : chip.value })}
            >
              {chip.label}
              <span className={cn('tabular-nums', !pressed && 'text-muted-foreground')}>{numbers.format(chips[chip.value])}</span>
            </Button>
          )
        })}
      </div>
    </div>
  )
}

/** The columns; `show` says from which width each one appears. */
const COLUMNS: { sort?: VideoSort; label: string; numeric: boolean; show: string }[] = [
  { sort: 'published', label: 'Video', numeric: false, show: '' },
  { sort: 'views', label: 'Views', numeric: true, show: '' },
  { sort: 'views_24h', label: 'Last 24h', numeric: true, show: 'hidden md:table-cell' },
  { sort: 'ctr', label: 'Click rate', numeric: true, show: 'hidden lg:table-cell' },
  { sort: 'watched', label: 'Watched', numeric: true, show: 'hidden lg:table-cell' },
  { label: 'Verdict', numeric: true, show: 'hidden sm:table-cell' },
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
        {list.total === 0 && !query.q && query.show === 'all'
          ? `No video released in the last ${query.period.replace('d', '')} days.`
          : 'No video matches these filters.'}
      </p>
    )
  }
  const showChannel = query.channel_id === undefined && list.channels.length > 1
  // Why some cells are a dash, said once under the table.
  const connected = new Set(
    list.channels.flatMap((channel) => channel.accounts.filter((a) => a.google.connected).map((a) => a.id)),
  )
  const unconnected = list.videos.some((video) => !connected.has(video.account_id))
  const waiting = list.videos.some(
    (video) => connected.has(video.account_id) && (video.studio?.ctr == null || video.studio?.avg_view_percentage == null),
  )
  const shortRates = list.videos.some((video) => video.is_short && video.studio?.ctr != null)
  return (
    <div className="flex flex-col gap-2">
      <table className="w-full text-sm tabular-nums">
        <caption className="sr-only">Videos, {sortLabel(query)}</caption>
        <thead>
          <tr className="border-b border-border text-muted-foreground">
            {COLUMNS.map((column) => {
              const { sort } = column
              const align = cn(column.numeric ? 'pl-3 text-right' : 'text-left', column.show)
              if (!sort) {
                return (
                  <th key={column.label} scope="col" className={cn('py-1 font-medium', align)}>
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
                  className={cn('py-1 font-medium whitespace-nowrap', align)}
                >
                  <Button
                    variant="ghost"
                    size="sm"
                    className={cn(column.numeric ? '-mr-2.5' : '-ml-2.5', active && 'text-foreground')}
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
            <VideoRow key={video.id} video={video} showChannel={showChannel} />
          ))}
        </tbody>
      </table>
      {(unconnected || waiting || shortRates) && (
        <p className="text-sm text-muted-foreground">
          {unconnected && (
            <>
              Click rate and watched need{' '}
              <a href={appHref('#/settings?section=connections')} className="underline underline-offset-2 hover:text-foreground">
                Google connected
              </a>
              .{' '}
            </>
          )}
          {waiting && 'Google sends them 1 to 2 days after release. '}
          {shortRates && "Greyed click rates are Shorts: don't compare them with long videos."}
        </p>
      )}
    </div>
  )
}

function VideoRow({ video, showChannel }: { video: Video; showChannel: boolean }) {
  const page = appHref(`#/videos/${video.id}`)
  const studio = video.studio
  return (
    <tr className="border-b border-border last:border-b-0">
      <td className="w-full max-w-0 py-2 pr-2">
        <div className="group flex items-center gap-3">
          {/* The title is the link for keyboard and screen readers; this one is for the pointer. */}
          <a href={page} tabIndex={-1} aria-hidden="true" className="w-20 shrink-0 sm:w-28">
            <Thumbnail video={video} />
          </a>
          <span className="flex min-w-0 flex-col items-start gap-0.5">
            <a
              href={page}
              className="line-clamp-2 rounded-sm font-medium text-pretty break-words group-hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              {video.title}
            </a>
            <span className="text-xs text-muted-foreground">
              {showChannel && (
                <>
                  <ChannelLink id={video.channel_id} name={video.channel_name} />
                  {' · '}
                </>
              )}
              <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
              {video.is_short && ' · Short'}
            </span>
            <Verdict verdict={video.verdict} className="mt-1 text-xs sm:hidden" />
          </span>
        </div>
      </td>
      <td className="py-2 pl-3 text-right whitespace-nowrap">{count(video.views, 'Hidden')}</td>
      <td className="hidden py-2 pl-3 text-right whitespace-nowrap md:table-cell">
        <span className="flex items-center justify-end gap-3">
          <span className="hidden xl:block">
            <Trend points={video.trend} />
          </span>
          {video.views_24h === null ? <Missing /> : gains.format(video.views_24h)}
        </span>
      </td>
      <td className={cn('hidden py-2 pl-3 text-right lg:table-cell', video.is_short && 'text-muted-foreground')}>
        {studio?.ctr == null ? <Missing /> : rate(studio.ctr)}
      </td>
      <td className="hidden py-2 pl-3 text-right lg:table-cell">
        {studio?.avg_view_percentage == null ? <Missing /> : percents.format(studio.avg_view_percentage / 100)}
      </td>
      <td className="hidden py-2 pl-3 text-right sm:table-cell">
        <Verdict verdict={video.verdict} />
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
  const column = query.sort === 'published' ? 'release date' : COLUMNS.find((c) => c.sort === query.sort)?.label.toLowerCase()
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
