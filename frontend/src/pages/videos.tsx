import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  LoaderCircle,
  RefreshCw,
  Search,
  TriangleAlert,
} from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  api,
  type Video,
  type VideoAccount,
  type VideoChannel,
  type VideoList,
  type VideoQuery,
  type VideoSort,
} from '@/lib/api'
import { useRequest } from '@/lib/use-request'
import { ApiError } from '@/pages/overview'

const numbers = new Intl.NumberFormat('en')
const dates = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric' })

const PERIODS: { value: NonNullable<VideoQuery['period']>; label: string }[] = [
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
  { value: '1y', label: '1 year' },
  { value: 'all', label: 'All time' },
]

const FORMATS: { value: NonNullable<VideoQuery['format']>; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'long', label: 'Videos' },
  { value: 'short', label: 'Shorts' },
]

const DEFAULT_QUERY: Required<Omit<VideoQuery, 'channel_id'>> & { channel_id?: number } = {
  q: '',
  period: 'all',
  format: 'all',
  sort: 'published',
  order: 'desc',
  page: 1,
}

export function VideosPage() {
  const [query, setQuery] = useState(DEFAULT_QUERY)
  const load = useCallback((signal: AbortSignal) => api.videos(query, signal), [query])
  const { state, reload, refresh } = useRequest(load)
  const [refreshing, setRefreshing] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  /** Change filters; any change but a page turn goes back to the first page. */
  const update = useCallback((change: Partial<VideoQuery>) => {
    setQuery((current) => ({ ...current, page: 1, ...change }))
  }, [])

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
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <ChannelStatuses channels={list.channels} />
        <div className="flex shrink-0 flex-col gap-2 sm:items-end">
          <Button onClick={refreshVideos} disabled={refreshing}>
            {refreshing ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}
            {refreshing ? 'Refreshing…' : 'Refresh videos'}
          </Button>
          <p className="text-sm text-muted-foreground tabular-nums">
            YouTube quota today: {numbers.format(list.quota.used)} of {numbers.format(list.quota.limit)}
          </p>
        </div>
      </div>
      {failure && <ErrorNote>{failure}</ErrorNote>}

      <Filters channels={list.channels} query={query} onChange={update} />
      <VideoTable list={list} query={query} onSort={(sort, order) => update({ sort, order })} />
      <Pager list={list} onPage={(page) => setQuery((current) => ({ ...current, page }))} />
    </div>
  )
}

function ChannelStatuses({ channels }: { channels: VideoChannel[] }) {
  return (
    <ul className="flex flex-col gap-1 text-sm">
      {channels.flatMap((channel) =>
        channel.accounts.map((account) => (
          <li key={account.id}>
            <SyncStatus name={channel.name} account={account} />
          </li>
        )),
      )}
    </ul>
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
    <p className="text-muted-foreground tabular-nums">
      {label}:{' '}
      {account.videos_synced_at
        ? `${numbers.format(count)} ${count === 1 ? 'video' : 'videos'}, updated ${since(account.videos_synced_at)}`
        : 'not fetched yet. Refresh videos to load them.'}
    </p>
  )
}

function Filters({
  channels,
  query,
  onChange,
}: {
  channels: VideoChannel[]
  query: typeof DEFAULT_QUERY
  onChange: (change: Partial<VideoQuery>) => void
}) {
  // Search as you type, once typing pauses.
  const [text, setText] = useState(query.q)
  useEffect(() => {
    if (text === query.q) return
    const timer = window.setTimeout(() => onChange({ q: text }), 300)
    return () => window.clearTimeout(timer)
  }, [text, query.q, onChange])

  return (
    <div className="flex flex-col gap-3 border-y border-border py-3">
      {channels.length > 1 && (
        <Toggles
          label="Channel"
          options={[
            { value: undefined, label: 'All channels' },
            ...channels.map((channel) => ({ value: channel.id, label: channel.name })),
          ]}
          value={query.channel_id}
          onChange={(channel_id) => onChange({ channel_id })}
        />
      )}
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
        <Toggles label="Released" options={PERIODS} value={query.period} onChange={(period) => onChange({ period })} />
        <Toggles label="Type" options={FORMATS} value={query.format} onChange={(format) => onChange({ format })} />
      </div>
    </div>
  )
}

/** A row of buttons where one is pressed, like tabs for a filter. */
function Toggles<T extends string | number | undefined>({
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

const COLUMNS: { sort: VideoSort; label: string; numeric: boolean }[] = [
  { sort: 'published', label: 'Released', numeric: false },
  { sort: 'views', label: 'Views', numeric: true },
  { sort: 'likes', label: 'Likes', numeric: true },
  { sort: 'comments', label: 'Comments', numeric: true },
]

function VideoTable({
  list,
  query,
  onSort,
}: {
  list: VideoList
  query: typeof DEFAULT_QUERY
  onSort: (sort: VideoSort, order: 'desc' | 'asc') => void
}) {
  if (list.videos.length === 0) {
    return (
      <p className="py-10 text-center text-muted-foreground">
        {list.total === 0 && !query.q && query.period === 'all' && query.format === 'all'
          ? 'No videos yet. Refresh videos to load them.'
          : 'No video matches these filters.'}
      </p>
    )
  }
  const showChannel = query.channel_id === undefined && list.channels.length > 1
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] text-sm tabular-nums">
        <caption className="sr-only">Videos, {sortLabel(query)}</caption>
        <thead>
          <tr className="border-b border-border text-muted-foreground">
            <th scope="col" className="py-2 pr-4 text-left font-medium">
              Video
            </th>
            {COLUMNS.map((column) => {
              const active = query.sort === column.sort
              const Arrow = query.order === 'desc' ? ArrowDown : ArrowUp
              return (
                <th
                  key={column.sort}
                  scope="col"
                  aria-sort={active ? (query.order === 'desc' ? 'descending' : 'ascending') : 'none'}
                  className={`py-1 font-medium last:pr-0 ${column.numeric ? 'pr-2 text-right' : 'pr-4 text-left'}`}
                >
                  <Button
                    variant="ghost"
                    size="sm"
                    className={`-mx-2 ${active ? 'text-foreground' : ''}`}
                    onClick={() => onSort(column.sort, active && query.order === 'desc' ? 'asc' : 'desc')}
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
    </div>
  )
}

function VideoRow({ video, showChannel }: { video: Video; showChannel: boolean }) {
  return (
    <tr className="border-b border-border last:border-b-0">
      <td className="py-2 pr-4">
        <a
          href={video.url}
          target="_blank"
          rel="noreferrer"
          className="group flex items-center gap-3 rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <span className="relative w-28 shrink-0">
            {video.thumbnail_url ? (
              <img src={video.thumbnail_url} alt="" loading="lazy" className="aspect-video w-full rounded-sm bg-muted object-cover" />
            ) : (
              <span className="flex aspect-video w-full items-center justify-center rounded-sm bg-muted">
                <Clapperboard className="size-4 text-muted-foreground" aria-hidden="true" />
              </span>
            )}
            {video.duration_seconds !== null && (
              <span className="absolute right-1 bottom-1 rounded-sm bg-black/80 px-1 text-xs leading-4 text-white">
                {duration(video.duration_seconds)}
              </span>
            )}
          </span>
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="line-clamp-2 font-medium text-pretty group-hover:underline">{video.title}</span>
            {(showChannel || video.is_short) && (
              <span className="text-xs text-muted-foreground">
                {[showChannel && video.channel_name, video.is_short && 'Short'].filter(Boolean).join(' · ')}
              </span>
            )}
          </span>
        </a>
      </td>
      <td className="py-2 pr-4 whitespace-nowrap text-muted-foreground">
        <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
      </td>
      <td className="py-2 pr-2 text-right">{count(video.views, 'Hidden')}</td>
      <td className="py-2 pr-2 text-right">{count(video.likes, 'Hidden')}</td>
      <td className="py-2 text-right">{count(video.comments, 'Off')}</td>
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

function sortLabel(query: typeof DEFAULT_QUERY) {
  const column = COLUMNS.find((c) => c.sort === query.sort)?.label.toLowerCase()
  return `sorted by ${column}, ${query.order === 'desc' ? 'highest or newest first' : 'lowest or oldest first'}`
}

/** A count, or a muted word when the platform does not share it. */
function count(value: number | null, missing: string) {
  return value === null ? <span className="text-muted-foreground">{missing}</span> : numbers.format(value)
}

/** 754 → "12:34", 3723 → "1:02:03". */
function duration(seconds: number) {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = String(seconds % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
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
    <div role="status" aria-label="Loading videos" className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <Skeleton className="h-10 w-2/3" />
      {Array.from({ length: 8 }, (_, index) => (
        <Skeleton key={index} className="h-16" />
      ))}
    </div>
  )
}
