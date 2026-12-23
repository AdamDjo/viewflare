import { useCallback, useEffect } from 'react'
import { Flame, MessageSquareText, Plus, Rocket, RotateCw, ShieldCheck, Sparkles, TrendingDown, TriangleAlert, type LucideIcon } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Change, Missing, NetSubscribers, Total } from '@/components/channel-figures'
import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type ChannelSummary, type Overview, type OverviewTotal, type TodayItem } from '@/lib/api'
import { appHref, type Period } from '@/lib/filter'
import { findingLine } from '@/lib/findings'
import { numbers } from '@/lib/format'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { ChannelList } from '@/pages/overview-channels'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000
const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' })

/** All the channels at once: what they add up to, what to do, and one piece of advice each. */
export function OverviewPage({ period }: { period: Period }) {
  const load = useCallback(
    async (signal: AbortSignal) => ({ period, data: await api.overview(undefined, period, signal) }),
    [period],
  )
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])

  if (state.status === 'error') return <ApiError onRetry={reload} />
  // Never show the figures of the previous period under the new one.
  if (state.status === 'loading' || state.data.period !== period) return <SummarySkeleton label="Loading Overview" />
  const { data } = state.data
  if (data.channels.length === 0) return <NoChannel />
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <Totals total={data.total} period={period} />
      <Actions data={data} />
      <ChannelList channels={data.channels} period={period} />
      <Advice channels={data.channels} />
      <Freshness data={data} />
    </div>
  )
}

const names = (list: string[]) => new Intl.ListFormat('en').format(list)

/** The channels added up. A channel a figure cannot count is named, never counted as zero. */
function Totals({ total, period }: { total: OverviewTotal; period: number }) {
  const notes = [
    total.views !== null && total.without_views.length > 0 && `Views leave out ${names(total.without_views)}.`,
    total.partial_views.length > 0 && `Partial history for ${names(total.partial_views)}.`,
    total.change !== null && total.without_change.length > 0 && `Trend leaves out ${names(total.without_change)}.`,
    total.net_subscribers !== null &&
      total.without_net_subscribers.length > 0 &&
      `Net subscribers leave out ${names(total.without_net_subscribers)}.`,
  ].filter(Boolean)
  return (
    <section aria-labelledby="total-title" className="flex flex-col gap-2">
      <h2 id="total-title" className="sr-only">
        All channels
      </h2>
      <dl className="flex flex-wrap gap-x-8 gap-y-2 tabular-nums">
        <Total label={`Views, last ${period} days`}>{total.views === null ? <Missing /> : numbers.format(total.views)}</Total>
        <Total label="Trend">
          <Change value={total.change} />
        </Total>
        <Total label="Net subscribers">
          <NetSubscribers value={total.net_subscribers} />
        </Total>
      </dl>
      {notes.length > 0 && <p className="text-sm text-muted-foreground">{notes.join(' ')}</p>}
    </section>
  )
}

/** The first thing the figures say about each channel, with a link to the proof. */
function Advice({ channels }: { channels: ChannelSummary[] }) {
  const { state, reload } = useRequest(api.insights, RELOAD_MS)
  if (state.status === 'loading') return <Skeleton className="h-24 w-full" />
  if (state.status === 'error') {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3">
        <p>Advice could not be loaded.</p>
        <Button size="sm" variant="outline" onClick={reload}>
          Try again
        </Button>
      </div>
    )
  }
  const rows = channels.flatMap((channel) => {
    const finding = state.data.channels.find((item) => item.id === channel.id)?.findings[0]
    return finding ? [{ channel, finding }] : []
  })
  if (rows.length === 0) return null
  return (
    <section aria-labelledby="advice-title" className="flex flex-col gap-3">
      <h2 id="advice-title" className="text-lg font-semibold">
        Advice
      </h2>
      <ul className="flex flex-col">
        {rows.map(({ channel, finding }) => {
          // One video proves it; several are listed on the channel's page.
          const video =
            finding.kind !== 'best' ? finding : finding.videos.length === 1 ? finding.videos[0] : undefined
          return (
            <li key={channel.id} className="flex items-start gap-3 border-t py-3 last:border-b">
              <ChannelAvatar name={channel.name} url={channel.avatar_url} className="size-9 text-sm" />
              <div className="min-w-0 break-words">
                <p>
                  <ChannelLink id={channel.id} name={channel.name} className="font-semibold" />
                  {' · '}
                  {findingLine(finding)}
                </p>
                <a
                  href={appHref(video ? `#/videos/${video.video_id}` : `#/channels/${channel.id}`)}
                  className="inline-block max-w-full truncate rounded-sm py-1 text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground"
                >
                  {video ? video.title : 'See the videos'}
                </a>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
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

export function Freshness({ data }: { data: Overview }) {
  const next = upcoming(data.next_run_at)
  return (
    <a href={appHref('#/videos')} className="self-start rounded-sm text-sm text-muted-foreground tabular-nums hover:text-foreground">
      {updated(data)}
      {next && ` · next refresh ${ago(next)}`}
    </a>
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

/** The few things most worth doing, most urgent first. */
export function Actions({ data, single = false }: { data: Overview; single?: boolean }) {
  return (
    <section aria-labelledby="actions-title" className="flex flex-col gap-3">
      <h2 id="actions-title" className="text-lg font-semibold">
        To do
      </h2>
      {data.today.length === 0 ? (
        <p className="border-y py-4 text-muted-foreground">Nothing urgent.</p>
      ) : (
        <ul className="flex flex-col">
          {data.today.map((item, index) => {
            const { icon: Icon, tone } = KINDS[item.kind]
            return (
              <li
                key={`${index}-${item.kind}-${item.href}`}
                className="grid grid-cols-[2.25rem_1fr] items-center gap-x-3.5 gap-y-2 border-t py-3 last:border-b sm:grid-cols-[2.25rem_1fr_auto]"
              >
                <span className={cn('grid size-9 place-items-center self-start rounded-lg', tone)}>
                  <Icon className="size-4.5" aria-hidden="true" />
                </span>
                <div className="min-w-0">
                  <p className="font-semibold break-words">{item.title}</p>
                  <p className="text-sm text-muted-foreground">
                    {!single && item.channel !== null && item.channel_id !== null && (
                      <>
                        <ChannelLink id={item.channel_id} name={item.channel} className="font-semibold text-foreground" />
                        {' · '}
                      </>
                    )}
                    {item.detail}
                  </p>
                </div>
                <Button asChild variant="outline" className="col-start-2 justify-self-start sm:col-start-auto">
                  <a href={appHref(item.action.href)} aria-label={`${item.action.label}: ${item.title}`}>
                    {item.action.label}
                  </a>
                </Button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

function NoChannel() {
  return (
    <section aria-labelledby="no-channel-title" className="flex flex-col items-start gap-6 rounded-sm border-2 border-foreground p-6 sm:p-10">
      <h2 id="no-channel-title" className="font-heading text-5xl leading-[0.9] font-extrabold text-balance uppercase sm:text-6xl">
        No channel yet
      </h2>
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
    </section>
  )
}

export function SummarySkeleton({ label }: { label: string }) {
  return (
    <div role="status" aria-label={label} className="mx-auto flex w-full max-w-3xl flex-col gap-3">
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-40 w-full" />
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
