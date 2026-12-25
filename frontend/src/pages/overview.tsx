import { useCallback, useEffect, type ReactNode } from 'react'
import { Flame, MessageSquareText, Plus, Rocket, RotateCw, ShieldCheck, Sparkles, TrendingDown, TriangleAlert, type LucideIcon } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { OverviewGrowth } from '@/components/growth'
import { OverviewMoney } from '@/components/money'
import { PageTabs } from '@/components/page-tabs'
import { FigureGrid, HighlightCard, MomentCard } from '@/components/figure-cards'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type Overview, type Platform, type TodayItem } from '@/lib/api'
import { appHref, type Period } from '@/lib/filter'
import { adviceList } from '@/lib/findings'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { AdviceList } from '@/pages/overview-advice'
import { ChannelList } from '@/pages/overview-channels'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000
const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' })

/** All the channels at once: what works and what to fix, then the channels, what to do, and advice. */
export function OverviewPage({ period, network }: { period: Period; network?: Platform }) {
  const load = useCallback(
    async (signal: AbortSignal) => ({ period, data: await api.overview(undefined, period, signal) }),
    [period],
  )
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  const insights = useRequest(api.insights, RELOAD_MS)
  const reloadInsights = insights.refresh
  useEffect(() => onSetupSignal('channels', reloadInsights), [reloadInsights])

  if (state.status === 'error') return <ApiError onRetry={reload} />
  // Never show the figures of the previous period under the new one.
  if (state.status === 'loading' || state.data.period !== period) return <SummarySkeleton label="Loading Overview" />
  const { data } = state.data
  if (data.channels.length === 0) return data.channels_off > 0 ? <AllOff /> : <NoChannel />
  // What only YouTube can fill is left out for the other channels, or altogether.
  const youtube = data.channels.filter((channel) => channel.source !== null)
  // Highlights, growth, money, to do and advice all come from YouTube.
  if (youtube.length === 0 || (network && network !== 'youtube')) {
    return <ChannelList channels={data.channels} period={period} network={network} />
  }
  const mixed = !network && data.channels.some((channel) => channel.networks.length > 0)
  const listed = network ? youtube : data.channels
  const found = insights.state.status === 'success' ? insights.state.data.channels : []
  const shown = [data.moment?.video_id, data.highlights?.works?.video_id].filter((id) => id != null)
  const advised = found.filter((channel) => youtube.some((item) => item.id === channel.id) && adviceList(channel, shown).length > 0).length
  return (
    <div className="flex w-full flex-col gap-6">
      <Highlighted data={data} period={period} named={mixed} />
      <PageTabs
        label="Overview sections"
        tabs={[
          { id: 'channels', label: 'Channels', content: <ChannelList channels={data.channels} period={period} network={network} /> },
          { id: 'growth', label: 'Growth', content: <YouTubeOnly named={mixed}><OverviewGrowth period={period} channels={listed} /></YouTubeOnly> },
          { id: 'money', label: 'Money', content: <YouTubeOnly named={mixed}><OverviewMoney period={period} channels={listed} /></YouTubeOnly> },
          { id: 'todo', label: 'To do', count: data.today.length, content: <Actions data={data} /> },
          {
            id: 'advice',
            label: 'Advice',
            count: advised,
            content: (
              <YouTubeOnly named={mixed}>
                <AdviceList shown={shown} channels={youtube} insights={found} status={insights.state.status} onRetry={insights.reload} />
              </YouTubeOnly>
            ),
          },
        ]}
      />
      <Freshness data={data} />
    </div>
  )
}

/** Says a block is about YouTube, where another network's figures are on the page too. */
export function YouTubeOnly({ named, children }: { named: boolean; children: ReactNode }) {
  if (!named) return children
  return (
    <div className="flex flex-col gap-3">
      <p className="font-semibold">YouTube</p>
      {children}
    </div>
  )
}

/** What works, what to fix first, and the video of the moment: one channel each, never a sum. */
function Highlighted({ data, period, named }: { data: Overview; period: number; named: boolean }) {
  const { highlights, moment } = data
  if (!highlights) return null
  const quiet = (nothing: string) => (highlights.compared ? nothing : 'Not enough to compare yet.')
  const of = named ? ' · YouTube' : ''
  return (
    <section aria-labelledby="highlights-title">
      <h2 id="highlights-title" className="sr-only">
        All channels, last {period} days
      </h2>
      <FigureGrid
        curve={false}
        views={
          <HighlightCard
            label={`What works${of}`}
            found={highlights.works}
            quiet={quiet('No clear rise.')}
          />
        }
      >
        <HighlightCard
          label={`Fix first${of}`}
          found={highlights.fix}
          quiet={quiet('No clear problem.')}
        />
        {moment && (
          <MomentCard
            video={moment}
            channel={data.channels.find((channel) => channel.id === moment.channel_id)?.name}
            network={named ? 'YouTube' : undefined}
          />
        )}
      </FigureGrid>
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
      <h2 id="actions-title" className="sr-only">
        To do
      </h2>
      {data.today.length === 0 ? (
        <p className="border-y py-4 text-muted-foreground">Nothing urgent.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {data.today.map((item, index) => {
            const { icon: Icon, tone } = KINDS[item.kind]
            return (
              <li
                key={`${index}-${item.kind}-${item.href}`}
                className="grid grid-cols-[2.25rem_1fr] items-center gap-x-3.5 gap-y-2 rounded-lg border bg-card p-4 sm:grid-cols-[2.25rem_1fr_auto]"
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
                <Button asChild variant={index === 0 ? 'default' : 'outline'} className="col-start-2 justify-self-start sm:col-start-auto">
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

function AllOff() {
  return <p className="w-full border-y py-4 text-muted-foreground">All channels are off.</p>
}

function NoChannel() {
  return (
    <section aria-labelledby="no-channel-title" className="flex flex-col items-start gap-6 rounded-sm border-2 border-foreground p-6 sm:p-10">
      <h2 id="no-channel-title" className="font-heading text-5xl leading-[0.9] font-extrabold text-balance uppercase sm:text-6xl">
        No channel yet
      </h2>
      <Button asChild size="lg">
        <a href={appHref('#/settings?add=channel')}>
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
    <div role="status" aria-label={label} className="flex w-full flex-col gap-3">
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
      className="flex w-full flex-col gap-4 rounded-lg border border-destructive/40 bg-destructive/5 p-6 sm:flex-row sm:items-start"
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
