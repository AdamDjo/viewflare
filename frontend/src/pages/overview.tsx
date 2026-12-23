import { useCallback, useEffect } from 'react'
import { Flame, MessageSquareText, Plus, Rocket, RotateCw, ShieldCheck, Sparkles, TrendingDown, TriangleAlert, type LucideIcon } from 'lucide-react'

import { ActionNotices } from '@/components/action-notices'
import { ChannelLink } from '@/components/channel-link'
import { TabBar } from '@/components/tab-bar'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type Overview, type TodayItem } from '@/lib/api'
import { appHref, setTab, useTab, type Filter } from '@/lib/filter'
import { announceChannelsChanged, onSetupSignal } from '@/lib/setup-events'
import { useChannelActions, type Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { ChannelPage } from '@/pages/overview-channel'
import { ChannelList } from '@/pages/overview-channels'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000
const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' })

/** The tabs of Overview; the bar shows once there is more than one. */
const TABS = [{ id: 'summary', label: 'Summary', Panel: Summary }]

export function OverviewPage({ filter }: { filter: Filter }) {
  const asked = useTab()
  const tab = TABS.find((item) => item.id === asked) ?? TABS[0]
  // Held here: archiving a channel leaves its page, and the confirmation must stay.
  const { act, notice, failure } = useChannelActions(announceChannelsChanged)
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      {TABS.length > 1 && <TabBar label="Overview sections" tabs={TABS} current={tab.id} onChange={setTab} />}
      {TABS.length > 1 ? (
        <div role="tabpanel" id={`panel-${tab.id}`} aria-labelledby={`tab-${tab.id}`} className="flex flex-col gap-6">
          <tab.Panel filter={filter} act={act} />
        </div>
      ) : (
        <tab.Panel filter={filter} act={act} />
      )}
      <ActionNotices notice={notice} failure={failure} />
    </div>
  )
}

function Summary({ filter, act }: { filter: Filter; act: Act }) {
  const { channel, period } = filter
  const load = useCallback(
    async (signal: AbortSignal) => ({ channel, period, data: await api.overview(channel, period, signal) }),
    [channel, period],
  )
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])

  if (state.status === 'error') return <ApiError onRetry={reload} />
  // Never show the figures of the previous filter under the new one.
  if (state.status === 'loading' || state.data.channel !== channel || state.data.period !== period) {
    return <SummarySkeleton />
  }
  const { data } = state.data
  if (data.channels.length === 0) return <NoChannel />
  const freshness = <Freshness data={data} />
  if (channel !== undefined) {
    return (
      <ChannelPage
        key={channel}
        card={data.channels[0]}
        period={period}
        actions={<Actions data={data} single />}
        freshness={freshness}
        act={act}
      />
    )
  }
  return (
    <>
      <Actions data={data} />
      <ChannelList channels={data.channels} period={period} />
      {freshness}
    </>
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
function Actions({ data, single = false }: { data: Overview; single?: boolean }) {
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

function SummarySkeleton() {
  return (
    <div role="status" aria-label="Loading Overview" className="flex flex-col gap-3">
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
