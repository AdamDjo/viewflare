import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Clapperboard, LoaderCircle, RefreshCw, Search, TrendingUp, TriangleAlert } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { NetworksOff } from '@/components/networks-off'
import { VideosViews } from '@/components/videos-views'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint, Missing, Thumbnail, Verdict } from '@/components/video-figures'
import {
  api,
  toApiError,
  type GoogleState,
  type Platform,
  type Video,
  type VideoAccount,
  type VideoList,
  type VideoQuery,
  type VideoShow,
  type VideoSort,
} from '@/lib/api'
import { appHref, type Filter } from '@/lib/filter'
import { dates, gains, numbers, percents, PLATFORM_LABELS, postKind, rate, since, when } from '@/lib/format'
import { useNetworkOn } from '@/lib/networks'
import { onSetupSignal } from '@/lib/setup-events'
import { erasureWarning, studioGap } from '@/lib/studio'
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
type Query = LocalQuery & { channel_id?: number; network?: Platform; period: NonNullable<VideoQuery['period']> }

// What only one kind of network can fill: asked of the other, the list stays by date.
const YOUTUBE_SORTS: VideoSort[] = ['views_24h', 'ctr', 'watched', 'subs']
const OTHER_SORTS: VideoSort[] = ['shares', 'saves']

const DEFAULT_LOCAL: LocalQuery = { q: '', show: 'all', sort: 'published', order: 'desc', page: 1 }
// Kept while the app is open, so Back from a video finds the same table.
let remembered = { filter: '', local: DEFAULT_LOCAL }

export function VideosPage({ filter }: { filter: Filter }) {
  const { channel, network, period } = filter
  const filterKey = `${channel ?? ''}-${network ?? ''}-${period}`
  const [stored, setStored] = useState(() => remembered)
  // Another channel or period starts again at the first page.
  const local = stored.filter === filterKey ? stored.local : { ...stored.local, page: 1 }
  const { q, order, page } = local
  const other = network !== undefined && network !== 'youtube'
  const show = other && (local.show === 'short' || local.show === 'long') ? 'all' : local.show
  const sort = network && (other ? YOUTUBE_SORTS : OTHER_SORTS).includes(local.sort) ? 'published' : local.sort
  const query: Query = useMemo(
    () => ({ q, show, sort, order, page, channel_id: channel, network, period: `${period}d` as Query['period'] }),
    [q, show, sort, order, page, channel, network, period],
  )
  useEffect(() => {
    remembered = { filter: filterKey, local: { q, show, sort, order, page } }
  }, [filterKey, q, show, sort, order, page])
  const load = useCallback((signal: AbortSignal) => api.videos(query, signal), [query])
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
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
      const error = toApiError(caught)
      // A limit reached is no failure: the reload says when the button works again.
      if (error.until) refresh()
      else setFailure(error.message)
    } finally {
      setRefreshing(false)
    }
  }, [refresh])

  if (state.status === 'loading') return <VideosSkeleton />
  if (state.status === 'error') return <ApiError onRetry={reload} />
  const list = state.data
  if (list.channels.length === 0) return <NothingListed />

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">
      <VideosViews current="list" />
      <RefreshBar list={list} channel={channel} network={network} failure={failure} refreshing={refreshing} onRefresh={refreshVideos} />
      <Filters query={query} chips={list.chips} has24h={list.has_24h} formats={list.networks.includes('youtube')} onChange={update} />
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
  network,
  failure,
  refreshing,
  onRefresh,
}: {
  list: VideoList
  channel?: number
  network?: Platform
  failure: string | null
  refreshing: boolean
  onRefresh: () => void
}) {
  const [open, setOpen] = useState(false)
  const chosen = list.channels
    .filter((item) => channel === undefined || item.id === channel)
    .flatMap((item) => item.accounts.map((account) => ({ name: item.name, account })))
    .filter(({ account }) => !network || account.platform === network)
  // The button, the automatic refresh and the quota are YouTube's.
  const accounts = chosen.filter(({ account }) => account.platform === 'youtube')
  const status = list.auto_refresh
  const run = status.last_run
  const broken = accounts.filter(({ account }) => account.google.needs_reconnect)
  const reconnect = broken.length > 0
  const dated = broken.filter(({ account }) => account.google.erase_on)
  const soonest = dated.sort((a, b) => (a.account.google.erase_on! < b.account.google.erase_on! ? -1 : 1))[0]
  const failed =
    failure !== null ||
    run?.ok === false ||
    /failed:/.test(run?.message ?? '') ||
    accounts.some(({ account }) => account.videos_error !== null)
  const warned = failed || reconnect || status.delay !== null
  const synced = accounts.flatMap(({ account }) => account.videos_synced_at ?? []).sort()
  const summary = failure
    ? "The refresh didn't work."
    : failed
      ? "Some figures couldn't be updated."
      : reconnect
        ? `Google needs to be connected again.${soonest ? erasureWarning(soonest.account.google) : ''}`
        : status.delay
          ? status.delay
        : status.paused_until
          ? `Videos update again ${when(status.paused_until)}.`
        : run && run.finished_at === null
          ? 'Refreshing…'
          : synced.length === 0
            ? 'Not fetched yet.'
            : `Updated ${since(synced[synced.length - 1])}${status.enabled ? '' : ', automatic refresh off'}.`
  if (accounts.length === 0) return <OtherFreshness accounts={chosen.map(({ account }) => account)} />
  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p
          role={failed ? 'alert' : undefined}
          className={cn('flex items-center gap-2 tabular-nums', warned ? 'text-destructive' : 'text-muted-foreground')}
        >
          {warned && <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />}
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
          <Button onClick={onRefresh} disabled={refreshing || status.refresh_again_at !== null}>
            {refreshing ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}
            {refreshing
              ? 'Refreshing…'
              : status.refresh_again_at
                ? `Refresh again ${when(status.refresh_again_at)}`
                : 'Refresh videos'}
          </Button>
        </div>
      </div>
      {open && (
        <div className="flex flex-col gap-1 frame p-4 break-words text-muted-foreground tabular-nums">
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
          {list.quota && (
            <p>
              YouTube quota today: {numbers.format(list.quota.used)} of {numbers.format(list.quota.limit)}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

/** Instagram and TikTok refresh by themselves; Settings has each account's state. */
function OtherFreshness({ accounts }: { accounts: VideoAccount[] }) {
  if (accounts.length === 0) return null
  const failed = accounts.some((account) => account.videos_error !== null)
  const synced = accounts.flatMap((account) => account.videos_synced_at ?? []).sort()
  if (failed) {
    return (
      <p role="alert" className="flex items-center gap-2 text-sm text-destructive">
        <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
        Some figures couldn't be updated.
        <a href={appHref('#/settings')} className="underline underline-offset-2">
          Open Settings
        </a>
      </p>
    )
  }
  return (
    <p className="text-sm text-muted-foreground tabular-nums">
      {synced.length === 0 ? 'Not fetched yet.' : `Updated ${since(synced[synced.length - 1])}.`}
    </p>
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
  has24h,
  formats,
  onChange,
}: {
  query: Query
  chips: VideoList['chips']
  has24h: boolean
  /** Whether YouTube videos are listed: Shorts and long are its formats. */
  formats: boolean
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
        {/* Rising needs a 24-hour figure; a pressed chip stays, to be released. */}
        {CHIPS.filter(
          (chip) =>
            query.show === chip.value ||
            (chip.value === 'rising' ? has24h : chip.value === 'short' || chip.value === 'long' ? formats : true),
        ).map((chip) => {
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

type Column = {
  sort?: VideoSort
  label: string
  /** From which width of the table it shows: the least useful columns leave first. */
  show: string
  /** Filled by YouTube alone: empty for a post of another network, and gone without YouTube. */
  youtube?: boolean
  /** Left out until a listed post has it. */
  given?: (video: Video) => number | null
  cell: (video: Video, google: GoogleState | undefined) => ReactNode
}

// The video itself is the first column, drawn apart.
/** A count of one post, quiet where its network does not give it. */
const plain = (value: number | null) => (value === null ? <Missing /> : numbers.format(value))

const COLUMNS: Column[] = [
  {
    sort: 'views',
    label: 'Views',
    show: '',
    cell: (v) =>
      v.views !== null ? numbers.format(v.views) : <Missing why={v.platform === 'youtube' ? 'YouTube hides this count.' : undefined} />,
  },
  {
    youtube: true,
    sort: 'views_24h',
    label: 'Last 24h',
    show: 'hidden @min-[40rem]:table-cell',
    cell: (v) => (
      <span className="flex flex-col items-end">
        {v.views_24h === null ? <Missing why="Needs a day of history and a recent refresh." /> : gains.format(v.views_24h)}
        {v.rising && (
          <span className="flex items-center gap-1 text-xs font-semibold text-rising">
            <TrendingUp className="size-3.5" aria-hidden="true" />
            Rising
          </span>
        )}
      </span>
    ),
  },
  {
    youtube: true,
    sort: 'ctr',
    label: 'CTR',
    show: 'hidden @min-[34rem]:table-cell',
    cell: (v, google) =>
      v.studio?.ctr == null ? (
        <Missing why={studioGap(v, google)} />
      ) : v.is_short ? (
        <Hint text="A Short: clicks outside the feed only. Don't compare it with long videos." className="text-muted-foreground">
          {rate(v.studio.ctr)}
        </Hint>
      ) : (
        rate(v.studio.ctr)
      ),
  },
  {
    youtube: true,
    sort: 'watched',
    label: 'Watched',
    show: 'hidden @min-[40rem]:table-cell',
    cell: (v, google) =>
      v.studio?.avg_view_percentage == null ? <Missing why={studioGap(v, google)} /> : percents.format(v.studio.avg_view_percentage / 100),
  },
  {
    sort: 'likes',
    label: 'Likes',
    show: 'hidden @min-[46rem]:table-cell',
    cell: (v) =>
      v.likes !== null ? numbers.format(v.likes) : <Missing why={v.platform === 'youtube' ? 'The channel hides likes on this video.' : undefined} />,
  },
  {
    sort: 'comments',
    label: 'Comments',
    show: 'hidden @min-[52rem]:table-cell',
    cell: (v) =>
      v.comments !== null ? numbers.format(v.comments) : <Missing why={v.platform === 'youtube' ? 'Comments are turned off on this video.' : undefined} />,
  },
  { sort: 'shares', label: 'Shares', show: 'hidden @min-[52rem]:table-cell', given: (v) => v.shares, cell: (v) => plain(v.shares) },
  { sort: 'saves', label: 'Saves', show: 'hidden @min-[55rem]:table-cell', given: (v) => v.saves, cell: (v) => plain(v.saves) },
  {
    youtube: true,
    sort: 'subs',
    label: 'New subs',
    show: 'hidden @min-[55rem]:table-cell',
    cell: (v, google) =>
      v.studio?.subscribers_gained == null ? <Missing why={studioGap(v, google)} /> : gains.format(v.studio.subscribers_gained),
  },
  {
    label: 'Verdict',
    show: 'hidden @min-[34rem]:table-cell',
    cell: (v) => (
      <span className="flex flex-col items-end gap-0.5">
        <Verdict verdict={v.verdict} />
        {v.verdict?.number && <span className="hidden text-xs text-muted-foreground @min-[64rem]:block">{v.verdict.number}</span>}
      </span>
    ),
  },
]

/** The empty list of one channel: a channel whose networks are all off says so instead. */
function NoVideo({ channel, children }: { channel: number; children: ReactNode }) {
  const on = useNetworkOn()
  const { state } = useRequest(useCallback((signal: AbortSignal) => api.channels(signal), []))
  if (state.status === 'loading') return null
  const found = state.status === 'success' ? state.data.find((item) => item.id === channel) : undefined
  const linked = found?.accounts.filter((account) => !account.archived_at) ?? []
  if (linked.length === 0 || linked.some((account) => on(account.platform))) return children
  return (
    <div className="py-10 text-center">
      <NetworksOff accounts={linked} />
    </div>
  )
}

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
    const empty = (
      <p className="py-10 text-center text-muted-foreground">
        {list.total === 0 && !query.q && query.show === 'all'
          ? `No video released in the last ${query.period.replace('d', '')} days.`
          : 'No video matches these filters.'}
      </p>
    )
    return query.channel_id === undefined ? empty : <NoVideo channel={query.channel_id}>{empty}</NoVideo>
  }
  // A column no listed video can fill is left out until one can.
  const youtube = list.networks.includes('youtube')
  const columns = COLUMNS.filter(
    (column) =>
      (list.has_24h || column.sort !== 'views_24h') &&
      (youtube || !column.youtube) &&
      (!column.given || list.videos.some((video) => column.given!(video) !== null)),
  )
  // Networks are not ranked against each other: a mixed list goes by date.
  const mixed = list.networks.length > 1
  const sorted: Query = mixed ? { ...query, sort: 'published' } : query
  const named = list.networks.some((network) => network !== 'youtube')
  const showChannel = query.channel_id === undefined && list.channels.length > 1
  const google = new Map(list.channels.flatMap((channel) => channel.accounts.map((account) => [account.id, account.google])))
  const header = (sort: VideoSort | undefined, label: string, numeric: boolean, show: string) => {
    const align = cn(numeric ? 'pl-3 text-right' : 'text-left', show)
    if (!sort || (mixed && sort !== 'published')) {
      return (
        <th key={label} scope="col" className={cn('py-1 font-medium', align)}>
          {label}
        </th>
      )
    }
    const active = sorted.sort === sort
    const Arrow = query.order === 'desc' ? ArrowDown : ArrowUp
    return (
      <th
        key={label}
        scope="col"
        aria-sort={active ? (query.order === 'desc' ? 'descending' : 'ascending') : 'none'}
        className={cn('py-1 font-medium whitespace-nowrap', align)}
      >
        <Button
          variant="ghost"
          size="sm"
          className={cn('gap-0.5 px-1', numeric ? '-mr-1' : '-ml-1', active && 'font-semibold text-foreground')}
          onClick={() => onSort(sort, active && query.order === 'desc' ? 'asc' : 'desc')}
        >
          {label}
          {active && <Arrow aria-hidden="true" />}
        </Button>
      </th>
    )
  }
  return (
    <div className="frame overflow-hidden px-3 sm:px-4">
      {/* Measured inside the frame, so the columns fit what is left. */}
      <div className="@container">
        <table className="w-full text-sm tabular-nums">
          <caption className="sr-only">Videos, {sortLabel(sorted)}</caption>
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              {header('published', 'Video', false, '')}
              {columns.map((column) => header(column.sort, column.label, true, column.show))}
            </tr>
          </thead>
          <tbody>
            {list.videos.map((video) => (
              <VideoRow key={video.id} columns={columns} video={video} google={google.get(video.account_id)} showChannel={showChannel} named={named} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function VideoRow({
  columns,
  video,
  google,
  showChannel,
  named,
}: {
  columns: Column[]
  video: Video
  google: GoogleState | undefined
  showChannel: boolean
  /** Say each post's network. */
  named: boolean
}) {
  const page = appHref(`#/videos/${video.id}`)
  return (
    <tr
      className="cursor-pointer border-b border-border last:border-b-0 hover:bg-muted/60"
      // The whole row opens the video; its own links and hints keep their job, and so does selecting text.
      onClick={(event) => {
        if ((event.target as Element).closest('a, button') || window.getSelection()?.toString()) return
        window.location.hash = page
      }}
    >
      <td className="w-full max-w-0 py-2 pr-2">
        <div className="group flex items-center gap-3">
          {/* The title is the link for keyboard and screen readers; this one is for the pointer. */}
          <a href={page} tabIndex={-1} aria-hidden="true" className="w-20 shrink-0 @min-[56rem]:w-24">
            <Thumbnail video={video} />
          </a>
          <span className="flex min-w-0 flex-col items-start gap-0.5">
            <a
              href={page}
              title={video.title}
              className="line-clamp-2 rounded-sm font-medium break-words group-hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              {video.title}
            </a>
            <span className="max-w-full text-xs text-muted-foreground @min-[34rem]:truncate">
              {showChannel && (
                <>
                  <ChannelLink id={video.channel_id} name={video.channel_name} />
                  {' · '}
                </>
              )}
              {named && `${postKind(video)} · `}
              <time dateTime={video.published_at}>{dates.format(new Date(video.published_at))}</time>
              {video.platform === 'youtube' && video.is_short && ' · Short'}
            </span>
            <span className="flex flex-wrap items-center gap-2 text-xs @min-[34rem]:hidden">
              {video.platform === 'youtube' && <span>{video.studio?.ctr == null ? 'CTR –' : `CTR ${rate(video.studio.ctr)}`}</span>}
              <Verdict verdict={video.verdict} className="text-xs" />
            </span>
          </span>
        </div>
      </td>
      {columns.map((column) => (
        <td key={column.label} className={cn('py-2 pl-3 text-right whitespace-nowrap', column.show)}>
          {column.youtube && video.platform !== 'youtube' ? <Missing /> : column.cell(video, google)}
        </td>
      ))}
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
  const column = query.sort === 'published' ? 'release date' : COLUMNS.find((c) => c.sort === query.sort)?.label
  return `sorted by ${column}, ${query.order === 'desc' ? 'highest or newest first' : 'lowest or oldest first'}`
}

/** "5 minutes ago", from an ISO date. */
function NothingListed() {
  const on = useNetworkOn()
  const ways = [
    on('youtube') && `with its ${PLATFORM_LABELS.youtube} link`,
    on('instagram') && 'connected to Instagram',
  ].filter(Boolean)
  return (
    <section
      aria-labelledby="no-videos-title"
      className="mx-auto flex w-full max-w-3xl flex-col gap-3 frame p-6 sm:p-8"
    >
      <Clapperboard className="size-6 text-muted-foreground" aria-hidden="true" />
      <h2 id="no-videos-title" className="font-heading text-2xl leading-none font-extrabold uppercase">
        No video yet
      </h2>
      <p className="max-w-[60ch] text-pretty text-muted-foreground">
        {ways.length > 0 ? `Add a channel ${ways.join(' or ')}` : 'Add a channel'}, and every video it
        publishes appears here.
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
    <div role="status" aria-label="Loading videos" className="mx-auto flex w-full max-w-7xl flex-col gap-3">
      <Skeleton className="h-10 w-2/3" />
      {Array.from({ length: 8 }, (_, index) => (
        <Skeleton key={index} className="h-16" />
      ))}
    </div>
  )
}
