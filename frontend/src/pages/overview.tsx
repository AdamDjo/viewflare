import { useCallback, useState, type ReactNode } from 'react'
import { Flame, MessageSquareText, Plus, Rocket, RotateCw, ShieldCheck, Sparkles, TrendingDown, TriangleAlert, type LucideIcon } from 'lucide-react'
import { Area, AreaChart, ResponsiveContainer, YAxis } from 'recharts'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type LineupChannel, type Overview, type PublishingTime, type TodayItem } from '@/lib/api'
import { appHref, type Filter } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000
const numbers = new Intl.NumberFormat('en')
const percents = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 0 })
const scores = new Intl.NumberFormat('en', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' })
const LINK = 'font-bold underline decoration-pop decoration-2 underline-offset-4'

export function OverviewPage({ filter }: { filter: Filter }) {
  const { channel, period } = filter
  const load = useCallback((signal: AbortSignal) => api.overview(channel, period, signal), [channel, period])
  const { state, reload } = useRequest(load, RELOAD_MS)

  if (state.status === 'loading') return <BillSkeleton />
  if (state.status === 'error') return <ApiError onRetry={reload} />
  const data = state.data
  if (data.channels.length === 0) return <EmptyBill />
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col">
      <Freshness data={data} />
      <Kpis kpis={data.kpis} period={period} single={channel !== undefined} />
      {channel === undefined ? (
        <SectionHead title="The lineup" note={`Your channels, billed by views gained in ${period} days`} />
      ) : (
        <SectionHead title="The channel" note="" />
      )}
      <div
        className={cn(
          'grid grid-cols-1 items-start gap-4',
          channel === undefined
            ? 'min-[761px]:grid-cols-2 min-[1151px]:grid-cols-[1.35fr_1fr_1fr]'
            : 'max-w-xl',
        )}
      >
        {data.channels.map((card, index) => (
          <ChannelCard key={card.id} channel={card} rank={index} period={period} single={channel !== undefined} />
        ))}
      </div>
      <SectionHead title="Today" note="What deserves your attention, most urgent first" />
      <Today data={data} />
    </div>
  )
}

function ago(iso: string) {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60_000)
  if (Math.abs(minutes) < 60) return relative.format(minutes, 'minute')
  if (Math.abs(minutes) < 48 * 60) return relative.format(Math.round(minutes / 60), 'hour')
  return relative.format(Math.round(minutes / 1440), 'day')
}

function updated(data: Overview) {
  if (data.youtube_accounts === 0) return 'No YouTube account connected yet'
  return data.updated_at ? `Updated ${ago(data.updated_at)}` : 'Not refreshed yet'
}

/** The next refresh, when it is more than a minute away. */
function upcoming(iso: string | null) {
  return iso && Date.parse(iso) - Date.now() > 60_000 ? iso : null
}

function Freshness({ data }: { data: Overview }) {
  const next = upcoming(data.next_run_at)
  return (
    <a href={appHref('#/videos')} className="mb-4 flex items-center gap-2 self-end text-sm text-muted-foreground tabular-nums hover:text-foreground">
      <span aria-hidden="true" className={cn('size-2 rounded-full', data.updated_at ? 'bg-rising' : 'bg-muted-foreground/50')} />
      {updated(data)}
      {next && ` · next refresh ${ago(next)}`}
    </a>
  )
}

function SectionHead({ title, note }: { title: string; note: string }) {
  return (
    <div className="mt-8 mb-3 flex flex-wrap items-baseline gap-x-3">
      <h2 className="font-heading text-2xl font-extrabold uppercase">{title}</h2>
      {note && <p className="text-sm text-muted-foreground">{note}</p>}
    </div>
  )
}

function Kpis({ kpis, period, single }: { kpis: Overview['kpis']; period: number; single: boolean }) {
  const change = kpis.views_change
  let viewsInfo: string | null = null
  if (kpis.views === null) viewsInfo = 'No history yet.'
  else if (change === null) viewsInfo = kpis.views_complete ? `No earlier ${period} days to compare yet.` : 'Partial: history is still filling.'
  return (
    <section aria-label={`Last ${period} days`} className="grid grid-cols-1 gap-px overflow-hidden rounded-lg border bg-border min-[561px]:grid-cols-3">
      <Kpi
        href={appHref('#/videos')}
        label={`Views · ${period} days`}
        value={kpis.views === null ? '—' : numbers.format(kpis.views)}
        info={viewsInfo}
        note={
          change !== null && (
            <>
              <span className={cn('font-bold', change < 0 ? 'text-destructive' : 'text-rising')}>
                {change < 0 ? '▼' : '▲'} {percents.format(Math.abs(change))}
              </span>{' '}
              vs previous {period} days
            </>
          )
        }
      />
      <Kpi
        href={appHref('#/videos')}
        label={`Published · ${period} days`}
        value={numbers.format(kpis.published)}
        info={`${numbers.format(kpis.published_previous)} in the ${period} days before${single ? '' : ` · ${kpis.published_channels} of ${kpis.channels} channels published`}.`}
      />
      <Kpi
        href={appHref('#/videos')}
        label="Rising now"
        value={numbers.format(kpis.rising)}
        info={kpis.rising === 1 ? 'One video is above its normal pace.' : 'Videos above their normal pace.'}
      />
    </section>
  )
}

function Kpi({ href, label, value, info, note }: { href: string; label: string; value: string; info: string | null; note?: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="bg-card px-4 py-3 hover:bg-muted">
      <a href={href} className="block">
        <div className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{label}</div>
        <div className="font-heading text-3xl leading-tight font-extrabold tabular-nums">{value}</div>
        {note && <div className="text-xs text-muted-foreground">{note}</div>}
      </a>
      {info && (
        <>
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="mt-1 text-xs font-semibold text-muted-foreground underline underline-offset-2 hover:text-foreground">
            {open ? 'Hide details' : 'Details'}
          </button>
          {open && <p className="mt-1 text-xs text-muted-foreground">{info}</p>}
        </>
      )}
    </div>
  )
}

const KINDS: Record<TodayItem['kind'], { icon: LucideIcon; tone: string }> = {
  rising: { icon: Flame, tone: 'bg-rising/12 text-rising' },
  sinking: { icon: TrendingDown, tone: 'bg-destructive/10 text-destructive' },
  launch: { icon: Sparkles, tone: 'bg-pop/25 text-foreground' },
  launch_above: { icon: Rocket, tone: 'bg-rising/12 text-rising' },
  launch_below: { icon: TrendingDown, tone: 'bg-destructive/10 text-destructive' },
  comments: { icon: MessageSquareText, tone: 'bg-muted text-foreground' },
  problem: { icon: TriangleAlert, tone: 'bg-warning/12 text-warning' },
}

/** The Today list shows this many lines; the rest is one click away. */
const TODAY_LIMIT = 3

function Today({ data }: { data: Overview }) {
  const [expanded, setExpanded] = useState(false)
  if (data.today.length === 0) {
    return (
      <p className="rounded-lg border bg-card p-5 text-muted-foreground">
        <span className="font-semibold text-foreground">Nothing urgent.</span> {updated(data)}.
      </p>
    )
  }
  const hidden = data.today.length - TODAY_LIMIT
  const items = expanded || hidden <= 0 ? data.today : data.today.slice(0, TODAY_LIMIT)
  return (
    <div>
      <ul className="overflow-hidden rounded-lg border bg-card">
        {items.map((item, index) => {
          const { icon: Icon, tone } = KINDS[item.kind]
          return (
            <li
              key={`${index}-${item.kind}-${item.href}`}
              className="grid grid-cols-[2.25rem_1fr] items-center gap-x-3.5 gap-y-2 border-b px-4 py-3 last:border-b-0 hover:bg-muted min-[761px]:grid-cols-[2.25rem_3.5rem_1fr_auto]"
            >
              <span className={cn('grid size-9 place-items-center rounded-lg', tone)}>
                <Icon className="size-4.5" aria-hidden="true" />
              </span>
              {item.thumbnail_url ? (
                <img src={item.thumbnail_url} alt="" className="hidden h-8 w-14 rounded-sm object-cover min-[761px]:block" />
              ) : (
                <span className="hidden min-[761px]:block" />
              )}
              <div className="min-w-0">
                <a href={appHref(item.href)} className="block rounded-sm font-semibold">
                  {item.title}
                </a>
                <p className="mt-0.5 text-sm text-muted-foreground">
                  {item.channel !== null && item.channel_id !== null && (
                    <ChannelLink
                      id={item.channel_id}
                      name={item.channel}
                      className="mr-1.5 inline-block rounded-full bg-muted px-2 py-0.5 text-xs font-bold"
                    />
                  )}
                  {item.detail}
                </p>
              </div>
              <Button
                asChild
                variant={item.kind === 'rising' || item.kind === 'launch_above' ? 'default' : 'outline'}
                className="col-start-2 justify-self-start min-[761px]:col-start-auto"
              >
                <a href={appHref(item.action.href)}>
                  {item.action.label}
                </a>
              </Button>
            </li>
          )
        })}
      </ul>
      {hidden > 0 && (
        <button type="button" onClick={() => setExpanded(!expanded)} className={cn(LINK, 'mt-3 inline-block')}>
          {expanded ? 'Show less' : `See the rest (${hidden} more)`}
        </button>
      )}
    </div>
  )
}

const BILLING = ['★ Headliner', 'Main stage', 'Opening act']

function momentum(channel: LineupChannel, period: number): { text: string; tone: string } {
  const change = channel.change === null ? '' : percents.format(Math.abs(channel.change))
  switch (channel.momentum) {
    case 'up':
      return { text: `🔥 +${change} views in ${period} days`, tone: 'bg-rising/12 text-rising' }
    case 'down':
      return { text: `↓ −${change} views in ${period} days`, tone: 'bg-destructive/10 text-destructive' }
    case 'steady':
      return { text: `→ steady over ${period} days`, tone: 'bg-muted text-muted-foreground' }
    case 'new':
      return { text: '✨ new channel', tone: 'bg-pop/25 text-foreground' }
    case 'no_youtube':
      return { text: 'no YouTube account', tone: 'bg-muted text-muted-foreground' }
    default:
      return { text: 'history still filling', tone: 'bg-muted text-muted-foreground' }
  }
}

function ChannelCard({
  channel,
  rank,
  period,
  single,
}: {
  channel: LineupChannel
  rank: number
  period: number
  single: boolean
}) {
  const head = rank === 0
  const badge = momentum(channel, period)
  const videos = appHref(`#/videos?channel=${channel.id}`)
  const subscribers = channel.subscribers
  const star = channel.star
  return (
    <article
      className={cn(
        'flex min-w-0 flex-col overflow-hidden rounded-xl border bg-card',
        head && 'border-2 border-foreground shadow-[6px_6px_0_var(--pop)] min-[761px]:col-span-2 min-[1151px]:col-span-1',
      )}
    >
      {!single && (
        <div
          className={cn(
            'px-4 py-1.5 font-heading text-sm font-extrabold tracking-widest uppercase',
            head ? 'bg-foreground text-background' : 'bg-muted text-muted-foreground',
          )}
        >
          {BILLING[Math.min(rank, BILLING.length - 1)]}
        </div>
      )}
      <a href={appHref(`#/?channel=${channel.id}`)} className="flex items-center gap-3 px-4 pt-4 pb-1.5 hover:underline">
        {channel.avatar_url ? (
          <img src={channel.avatar_url} alt="" referrerPolicy="no-referrer" className="size-12 rounded-full border-2 border-foreground object-cover" />
        ) : (
          <span aria-hidden="true" className="grid size-12 place-items-center rounded-full border-2 border-foreground font-heading text-xl font-extrabold uppercase">
            {channel.name.slice(0, 1)}
          </span>
        )}
        <div className="min-w-0">
          <h3 className={cn('font-heading leading-none font-extrabold break-words uppercase', head ? 'text-4xl' : 'text-2xl')}>
            {channel.name}
          </h3>
          <span className={cn('mt-1 inline-block rounded-full px-2 py-0.5 text-xs font-bold', badge.tone)}>{badge.text}</span>
          {channel.unread_emails !== null && (
            <span className="mt-1 ml-1.5 inline-block rounded-full border border-border px-2 py-0.5 text-xs font-semibold text-muted-foreground">
              {channel.unread_emails} unread {channel.unread_emails === 1 ? 'email' : 'emails'}
            </span>
          )}
        </div>
      </a>

      {channel.momentum !== 'no_youtube' && (
        <>
          <a href={videos} aria-label={`Videos of ${channel.name}`}>
            <Sparkline channel={channel} filled={head} />
          </a>
          <a href={videos} className="flex items-baseline justify-between gap-3 px-4 pt-2 pb-3 tabular-nums">
            <span className={cn('font-heading leading-none font-extrabold', head ? 'text-4xl' : 'text-3xl')}>
              {channel.views === null ? '—' : numbers.format(channel.views)}
              <small className="ml-1.5 font-sans text-xs font-semibold text-muted-foreground">
                views · {period} days{!channel.views_complete && ' (partial)'}
              </small>
            </span>
            <span className="text-xs text-muted-foreground">
              {channel.new_videos} {channel.new_videos === 1 ? 'new video' : 'new videos'}
            </span>
          </a>
        </>
      )}

      {star && (
        <a
          href={appHref(`#/videos/${star.video_id}`)}
          className={cn('mx-4 grid items-center gap-3 rounded-lg bg-muted p-2.5', head ? 'grid-cols-[12rem_1fr]' : 'grid-cols-[9rem_1fr]')}
        >
          {star.thumbnail_url ? <img src={star.thumbnail_url} alt="" className="aspect-video w-full rounded object-cover" /> : <span />}
          <div className="min-w-0">
            <div className="text-[0.6875rem] font-bold tracking-wide text-muted-foreground uppercase">{star.label}</div>
            <div className="mt-0.5 mb-1.5 line-clamp-2 text-sm leading-snug font-semibold">{star.title}</div>
            <div className={cn('font-heading text-2xl leading-none font-extrabold', star.score !== null && star.score >= 1 && 'text-rising')}>
              {star.score !== null ? `×${scores.format(star.score)}` : numbers.format(star.views ?? 0)}{' '}
              <small className="font-sans text-xs font-semibold text-muted-foreground">
                {star.score !== null ? 'your normal' : 'views'}
              </small>
            </div>
          </div>
        </a>
      )}

      {head && channel.advice && (
        <div className="mx-4 mt-3 rounded-r-lg border-l-4 border-pop bg-pop/20 px-3.5 py-3 text-sm">
          <b className="mb-0.5 block text-[0.6875rem] tracking-wide uppercase">{channel.advice.title} · all videos</b>
          {channel.advice.text}
        </div>
      )}

      {channel.momentum !== 'no_youtube' && channel.video_count < channel.min_videos && (
        <a href={videos} className="mx-4 block rounded-lg border-[1.5px] border-dashed p-3.5 text-sm text-muted-foreground">
          <b className="block text-foreground">Too early to compare.</b>
          After {channel.min_videos} videos, ViewFlare learns this channel's normal and shows its star video and advice.
          <Bar share={channel.video_count / channel.min_videos} tone="bg-pop" className="mt-2.5" />
          <span className="mt-1.5 block text-xs">
            {channel.video_count} of {channel.min_videos} videos
          </span>
        </a>
      )}

      {channel.publishing_time && <PublishingWindow timing={channel.publishing_time} />}

      {channel.momentum === 'no_youtube' ? (
        <p className="px-4 pt-2 pb-4 text-sm text-muted-foreground">
          Figures need a YouTube account. <a href={appHref('#/settings')} className={cn(LINK, 'text-foreground')}>Settings</a>
        </p>
      ) : (
        <a href={appHref('#/settings')} className="grid gap-2 px-4 pt-3.5 pb-4 text-xs text-muted-foreground tabular-nums">
          <span className="flex justify-between gap-3">
            <span>Subscribers</span>
            <b className="text-foreground">
              {subscribers === null ? 'not available yet' : `${numbers.format(subscribers)} / ${numbers.format(channel.subscribers_goal)}`}
            </b>
          </span>
          <Bar share={(subscribers ?? 0) / channel.subscribers_goal} tone="bg-foreground" />
        </a>
      )}
    </article>
  )
}

function formatHour(hour: number) {
  return `${String(hour).padStart(2, '0')}:00`
}

function PublishingWindow({ timing }: { timing: PublishingTime }) {
  return (
    <div className="mx-4 mt-3 border-t pt-3 text-sm tabular-nums">
      <p className="font-semibold">Best time to post</p>
      {timing.status === 'recommended' ? (
        <>
          <p>Try {formatHour(timing.start_hour)}–{formatHour(timing.end_hour)} UTC</p>
          <p className="text-xs text-muted-foreground">
            All history: {timing.format === 'shorts' ? 'Shorts' : 'Long videos'} typically had{' '}
            {numbers.format(timing.views)} views around 24 h in this window ({numbers.format(timing.launches)} launches),
            compared with {numbers.format(timing.other_views)} views at other times ({numbers.format(timing.other_launches)} launches).
          </p>
        </>
      ) : (
        <p className="text-xs text-muted-foreground">
          {timing.status === 'insufficient_history'
            ? 'Not enough first-day history across different times yet.'
            : 'No publishing time stands out in the first-day views.'}
        </p>
      )}
    </div>
  )
}

function Bar({ share, tone, className }: { share: number; tone: string; className?: string }) {
  return (
    <span aria-hidden="true" className={cn('block h-1.5 overflow-hidden rounded-full bg-muted', className)}>
      <span className={cn('block h-full rounded-full', tone)} style={{ width: `${Math.min(100, share * 100)}%` }} />
    </span>
  )
}

function Sparkline({ channel, filled }: { channel: LineupChannel; filled: boolean }) {
  if (channel.daily_views.length < 2) {
    return <p className="px-4 pt-2 text-xs text-muted-foreground">The daily curve needs 2 full days of history in this period.</p>
  }
  const data = channel.daily_views.map(([time, views]) => ({ time, views }))
  const gradient = `spark-${channel.id}`
  return (
    <div
      role="img"
      aria-label={`Daily views of ${channel.name} over ${data.length} days`}
      className={cn('px-4 pt-1', filled ? 'h-[4.5rem]' : 'h-[3.75rem]')}
    >
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 3, right: 0, bottom: 1, left: 0 }}>
          <defs>
            <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="var(--pop)" stopOpacity={0.55} />
              <stop offset="1" stopColor="var(--pop)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <YAxis hide domain={[0, 'dataMax']} />
          <Area
            dataKey="views"
            type="linear"
            stroke="var(--foreground)"
            strokeWidth={2.5}
            fill={filled ? `url(#${gradient})` : 'none'}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}

function EmptyBill() {
  return (
    <section
      aria-labelledby="empty-bill-title"
      className="mx-auto flex w-full max-w-5xl flex-col rounded-sm border-2 border-foreground"
    >
      <div className="flex flex-col gap-4 p-6 sm:p-10">
        <h2
          id="empty-bill-title"
          className="font-heading text-5xl leading-[0.9] font-extrabold text-balance uppercase sm:text-6xl lg:text-7xl"
        >
          Nothing on the bill yet
        </h2>
        <p className="max-w-[60ch] text-pretty text-muted-foreground">
          A channel groups the YouTube, TikTok and Instagram accounts you publish under, plus its
          contact email. Add one, and its videos take their place on this bill, the fastest growing
          on top.
        </p>
      </div>

      {/* The empty lineup: the billing steps down by tier, like a festival poster. */}
      <ol aria-hidden="true" className="px-6 sm:px-10">
        <TierLine label="Headliner" slots={1} className="text-5xl sm:text-6xl" />
        <TierLine label="Main stage" slots={2} className="text-3xl sm:text-4xl" />
        <TierLine label="Also playing" slots={3} className="text-xl sm:text-2xl" />
      </ol>

      <div className="mt-6 flex flex-col gap-4 border-t-2 border-foreground p-6 sm:flex-row sm:items-center sm:justify-between sm:px-10">
        <Button asChild size="lg">
          <a href={appHref('#/settings')}>
            <Plus />
            Add a channel
          </a>
        </Button>
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
          Read-only: ViewFlare never posts or replies for you.
        </p>
      </div>
    </section>
  )
}

function TierLine({ label, slots, className }: { label: string; slots: number; className: string }) {
  return (
    <li className="flex items-baseline justify-between gap-4 border-t border-border py-3">
      <span className={`font-heading leading-none font-extrabold text-muted-foreground/45 uppercase ${className}`}>
        {Array.from({ length: slots }, () => 'TBA').join(' · ')}
      </span>
      <span className="shrink-0 text-sm text-muted-foreground">{label}</span>
    </li>
  )
}

function BillSkeleton() {
  return (
    <div role="status" aria-label="Loading channels" className="mx-auto flex w-full max-w-5xl flex-col gap-3">
      <Skeleton className="h-20 w-full" />
      <div className="grid grid-cols-2 gap-3">
        <Skeleton className="h-11" />
        <Skeleton className="h-11" />
      </div>
      <div className="grid grid-cols-3 gap-3">
        <Skeleton className="h-8" />
        <Skeleton className="h-8" />
        <Skeleton className="h-8" />
      </div>
    </div>
  )
}

export function ApiError({ onRetry }: { onRetry: () => void }) {
  return (
    <section
      role="alert"
      className="mx-auto flex w-full max-w-5xl flex-col gap-4 rounded-lg border border-destructive/40 bg-destructive/5 p-6 sm:flex-row sm:items-start"
    >
      <TriangleAlert className="size-5 shrink-0 text-destructive" aria-hidden="true" />
      <div className="flex flex-1 flex-col gap-1">
        <h2 className="font-semibold">Can't reach the ViewFlare API</h2>
        <p className="text-sm text-muted-foreground">
          Start it with <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">python -m viewflare</code>,
          then try again.
        </p>
      </div>
      <Button variant="outline" onClick={onRetry}>
        <RotateCw />
        Try again
      </Button>
    </section>
  )
}
