import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Plus } from 'lucide-react'

import { AccountLine } from '@/components/account-line'
import { ChannelDialog } from '@/components/add-channel'
import { ChannelAvatar } from '@/components/channel-avatar'
import { Trend, Verdict } from '@/components/channel-figures'
import { ChannelMenu, EmailDialog, RenameForm } from '@/components/channel-menu'
import { ChannelGrowth } from '@/components/growth'
import { ChannelMoney } from '@/components/money'
import { Findings } from '@/components/findings'
import { NetworkFigures } from '@/components/network-figures'
import { NetworksOff } from '@/components/networks-off'
import { PageTabs } from '@/components/page-tabs'
import { FigureGrid, MomentCard, NetCard, ViewsCard } from '@/components/figure-cards'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { api, type Channel, type ChannelSummary, type NetworkSummary, type Platform, type PublishingTime } from '@/lib/api'
import { appHref, type Period } from '@/lib/filter'
import { day, numbers, PLATFORM_LABELS } from '@/lib/format'
import { adviceList } from '@/lib/findings'
import { canAddNetwork, useNetworkOn, usePendingInstagram } from '@/lib/networks'
import { onSetupSignal } from '@/lib/setup-events'
import type { Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'
import { Actions, ApiError, Freshness, SummarySkeleton, YouTubeOnly } from '@/pages/overview'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000

/** The page of one channel. */
export function ChannelPage({ id, period, network, act }: { id: number; period: Period; network?: Platform; act: Act }) {
  const load = useCallback(
    async (signal: AbortSignal) => {
      const [data, insights] = await Promise.all([api.overview(id, period, signal), api.insights(signal)])
      return { period, data, insight: insights.channels.find((channel) => channel.id === id) }
    },
    [id, period],
  )
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  // Held here: adding YouTube replaces the panel that opened the dialog.
  const [adding, setAdding] = useState<Channel | null>(null)

  if (state.status === 'error') return <ApiError onRetry={reload} />
  // Never show the figures of the previous period under the new one.
  if (state.status === 'loading' || state.data.period !== period) return <SummarySkeleton label="Loading the channel" />
  const { data, insight } = state.data
  // The API answers with every channel when the one asked for is unknown or archived.
  const card = data.channels.length > 0 && data.channels[0].id === id ? data.channels[0] : undefined
  if (!card) return <NoSuchChannel />
  const shown = card.video ? [card.video.video_id] : []
  const youtube = card.source !== null && (!network || network === 'youtube')
  const others = card.networks.filter((item) => !network || item.network === network)
  // Several networks on the page: what only YouTube fills says so.
  const mixed = youtube && others.length > 0
  return (
    <div className="flex w-full flex-col gap-6">
      <Header card={card} network={network} act={act} />
      {adding && <ChannelDialog channel={adding} onClose={() => setAdding(null)} />}
      {!youtube ? (
        <>
          {others.length > 0 && (
            <SideBySide>
              {others.map((summary) => (
                <NetworkCard key={summary.network} summary={summary} period={period} />
              ))}
            </SideBySide>
          )}
          {card.source === null && !network && <Networks id={id} onAdd={setAdding} />}
        </>
      ) : (
        <>
          {/* A channel that is off has its figures, and nothing to do or be advised. */}
          <PageTabs
            label="Channel sections"
            tabs={[
              { id: 'views', label: 'Views', content: <Figures card={card} period={period} others={others} /> },
              { id: 'growth', label: 'Growth', content: <YouTubeOnly named={mixed}><ChannelGrowth key={id} id={id} period={period} /></YouTubeOnly> },
              { id: 'money', label: 'Money', content: <YouTubeOnly named={mixed}><ChannelMoney key={id} id={id} period={period} act={act} /></YouTubeOnly> },
              ...(card.off
                ? []
                : [
                    { id: 'todo', label: 'To do', count: data.today.length, content: <YouTubeOnly named={mixed}><Actions data={data} single /></YouTubeOnly> },
                    {
                      id: 'advice',
                      label: 'Advice',
                      count: insight && adviceList(insight, shown).length,
                      content: insight && <YouTubeOnly named={mixed}><Findings channel={insight} shown={shown} /></YouTubeOnly>,
                    },
                  ]),
            ]}
          />
          <Freshness data={data} />
        </>
      )}
    </div>
  )
}

function SideBySide({ children }: { children: ReactNode }) {
  return <div className="grid gap-6 md:grid-cols-[repeat(auto-fit,minmax(18rem,1fr))]">{children}</div>
}

/** One network's figures, under its name. */
function NetworkCard({ summary, period }: { summary: NetworkSummary; period: number }) {
  return (
    <Card offset="sm" className="flex min-w-0 flex-col gap-3 p-4 sm:p-5">
      <h2 className="text-sm text-muted-foreground">
        {PLATFORM_LABELS[summary.network]}, last {period} days
      </h2>
      <NetworkFigures summary={summary} />
    </Card>
  )
}

/**
 * The views and their curve, and beside them subscribers, the video of the moment and the best
 * time. With other networks, each network's figures first, side by side.
 */
function Figures({ card, period, others }: { card: ChannelSummary; period: number; others: NetworkSummary[] }) {
  const note = [
    card.through ? `Google figures up to ${day(card.through)}` : 'Public view counts',
    !card.views_complete && 'partial history',
  ]
    .filter(Boolean)
    .join(', ')
  const views = (
        <ViewsCard
          views={card.views}
          period={period}
          points={card.daily_views}
          // No chip when the reason beside the figure already starts with its words.
          aside={card.verdict && !card.verdict.reason.startsWith(card.verdict.word) && <Verdict verdict={card.verdict} />}
          trend={
            // A rise that is ending is said in full, as on Overview, never as a green figure.
            card.verdict && (
              <Trend
                value={card.verdict.word === 'Slowing lately' ? null : card.change}
                period={period}
                reason={card.verdict.reason}
              />
            )
          }
        >
          {note}.{card.daily_views.length < 2 && ' The daily curve needs 2 days of history.'}
        </ViewsCard>
  )
  const rest = (
    <>
      <NetCard
        value={card.net_subscribers}
        period={period}
        note={
          card.net_subscribers === null && (
            <a href={appHref('#/settings?section=connections')} className="underline underline-offset-2 hover:text-foreground">
              Connect Google
            </a>
          )
        }
      />
      {card.video && <MomentCard video={card.video} />}
      {card.publishing_time?.status === 'recommended' && (
        <Card offset="sm" className="p-4 sm:p-5">
          <BestTime timing={card.publishing_time} />
        </Card>
      )}
    </>
  )
  if (others.length === 0) {
    return (
      <FigureGrid curve={card.daily_views.length > 1} views={views}>
        {rest}
      </FigureGrid>
    )
  }
  return (
    <div className="flex flex-col gap-6">
      <SideBySide>
        {views}
        {others.map((summary) => (
          <NetworkCard key={summary.network} summary={summary} period={period} />
        ))}
      </SideBySide>
      <p className="font-semibold">YouTube</p>
      <SideBySide>{rest}</SideBySide>
    </div>
  )
}

/** A channel without YouTube: its accounts and their state, nothing empty. */
function Networks({ id, onAdd }: { id: number; onAdd: (channel: Channel) => void }) {
  const load = useCallback((signal: AbortSignal) => api.channels(signal), [])
  const { state, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  const channels = state.status === 'success' ? state.data : []
  usePendingInstagram(channels, refresh)
  const on = useNetworkOn()
  const channel = channels.find((item) => item.id === id)
  if (!channel) return null
  const linked = channel.accounts.filter((account) => !account.archived_at)
  const accounts = linked.filter((account) => on(account.platform))
  if (accounts.length === 0 && linked.length > 0) return <NetworksOff accounts={linked} />
  return (
    <div className="flex flex-col items-start gap-4">
      {accounts.length > 0 && (
        <ul className="frame flex w-full flex-col gap-3 p-4">
          {accounts.map((account) => (
            <AccountLine key={account.id} account={account} channel={channel} />
          ))}
        </ul>
      )}
      {canAddNetwork(channel, on) && (
        <Button variant="outline" onClick={() => onAdd(channel)}>
          <Plus aria-hidden="true" />
          Add a network
        </Button>
      )}
    </div>
  )
}

function NoSuchChannel() {
  return (
    <p className="w-full border-y py-4 text-muted-foreground">
      This channel does not exist or is archived.{' '}
      <a href={appHref('#/')} className="font-semibold text-foreground underline underline-offset-4">
        Go to Overview
      </a>
    </p>
  )
}

function Header({ card, network, act }: { card: ChannelSummary; network?: Platform; act: Act }) {
  const load = useCallback((signal: AbortSignal) => Promise.all([api.channels(signal), api.features(signal)]), [])
  const { state, refresh } = useRequest(load)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  const [renaming, setRenaming] = useState(false)
  const name = useRef<HTMLHeadingElement>(null)
  // The rename form is gone when it closes: keep focus on the name.
  const stopRenaming = () => {
    setRenaming(false)
    requestAnimationFrame(() => name.current?.focus())
  }
  const [editingEmail, setEditingEmail] = useState(false)
  const [channels, features] = state.status === 'success' ? state.data : [[], []]
  const channel = channels.find((item) => item.id === card.id)
  const subtitle = [
    // Only YouTube's are known.
    card.subscribers !== null &&
      (!network || network === 'youtube') &&
      `${numbers.format(card.subscribers)} ${card.networks.length > 0 && !network ? 'YouTube ' : ''}${card.subscribers === 1 ? 'subscriber' : 'subscribers'}`,
    !!card.unread_emails && `${card.unread_emails} unread ${card.unread_emails === 1 ? 'email' : 'emails'}`,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 sm:flex-nowrap">
        <ChannelAvatar name={card.name} url={card.avatar_url} className="size-14 text-xl" />
        <div className="min-w-0 flex-1">
          {renaming && channel ? (
            <RenameForm channel={channel} onDone={stopRenaming} act={act} />
          ) : (
            <>
              <h2 ref={name} tabIndex={-1} className="truncate font-heading text-3xl leading-none font-extrabold uppercase outline-none">{card.name}</h2>
              <p className="text-sm text-muted-foreground tabular-nums">
                {card.off && <span className="font-semibold text-foreground">Channel off{subtitle && ' · '}</span>}
                {subtitle}
              </p>
            </>
          )}
        </div>
        {(card.source !== null || card.networks.length > 0) && (
          <Button asChild variant="outline" className="order-last w-full shrink-0 sm:order-none sm:w-auto">
            <a href={appHref('#/videos')} aria-label={`All videos of ${card.name}`}>
              All videos
            </a>
          </Button>
        )}
        {channel && (
          <ChannelMenu
            channel={channel}
            others={channels.filter((item) => item.id !== channel.id)}
            featureList={features}
            act={act}
            onRename={() => setRenaming(true)}
            onEditEmail={() => setEditingEmail(true)}
            onArchived={() => (window.location.hash = appHref('#/'))}
          />
        )}
      </div>
      {editingEmail && channel && <EmailDialog channel={channel} onClose={() => setEditingEmail(false)} act={act} />}
    </div>
  )
}

function formatHour(hour: number) {
  return `${String(hour).padStart(2, '0')}:00`
}

/** One line; the numbers behind it on hover or focus. */
function BestTime({ timing }: { timing: Extract<PublishingTime, { status: 'recommended' }> }) {
  return (
    <p className="tabular-nums">
      <span className="text-muted-foreground">Best time to post · </span>
      <Tooltip>
        <TooltipTrigger className="rounded-sm font-semibold underline decoration-dotted underline-offset-4">
          {formatHour(timing.start_hour)}–{formatHour(timing.end_hour)} UTC
        </TooltipTrigger>
        <TooltipContent>
          {timing.format === 'shorts' ? 'Shorts' : 'Long videos'} published then typically had {numbers.format(timing.views)}{' '}
          views at 24 h ({numbers.format(timing.launches)} launches), against {numbers.format(timing.other_views)} at other
          times ({numbers.format(timing.other_launches)}).
        </TooltipContent>
      </Tooltip>
    </p>
  )
}
