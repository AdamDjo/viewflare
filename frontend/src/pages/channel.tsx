import { useCallback, useEffect, useRef, useState } from 'react'
import { Eye, TrendingUp, Users } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Change, Missing, NetSubscribers, Verdict } from '@/components/channel-figures'
import { ChannelMenu, EmailDialog, RenameForm } from '@/components/channel-menu'
import { Findings } from '@/components/findings'
import { PageTabs } from '@/components/page-tabs'
import { StatCard } from '@/components/stat-card'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ViewsChart } from '@/components/views-chart'
import { api, type ChannelSummary, type PublishingTime } from '@/lib/api'
import { appHref, type Period } from '@/lib/filter'
import { day, NETWORK, numbers } from '@/lib/format'
import { onSetupSignal } from '@/lib/setup-events'
import type { Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'
import { Actions, ApiError, Freshness, SummarySkeleton } from '@/pages/overview'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000

/** The page of one channel. */
export function ChannelPage({ id, period, act }: { id: number; period: Period; act: Act }) {
  const load = useCallback(
    async (signal: AbortSignal) => {
      const [data, insights] = await Promise.all([api.overview(id, period, signal), api.insights(signal)])
      return { period, data, insight: insights.channels.find((channel) => channel.id === id) }
    },
    [id, period],
  )
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])

  if (state.status === 'error') return <ApiError onRetry={reload} />
  // Never show the figures of the previous period under the new one.
  if (state.status === 'loading' || state.data.period !== period) return <SummarySkeleton label="Loading the channel" />
  const { data, insight } = state.data
  // The API answers with every channel when the one asked for is unknown or archived.
  const card = data.channels.length > 0 && data.channels[0].id === id ? data.channels[0] : undefined
  if (!card) return <NoSuchChannel />
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6">
      <Header card={card} act={act} />
      <PageTabs
        label="Channel sections"
        tabs={[
          { id: 'views', label: 'Views', content: <Figures card={card} period={period} /> },
          { id: 'todo', label: 'To do', count: data.today.length, content: <Actions data={data} single /> },
          {
            id: 'advice',
            label: 'Advice',
            count: insight?.findings.length,
            content: insight && <Findings channel={insight} />,
          },
        ]}
      />
      <Freshness data={data} />
    </div>
  )
}

/** The figures, the curve, and beside it the video of the moment and the best time. */
function Figures({ card, period }: { card: ChannelSummary; period: number }) {
  // A Growth tab (#74) and a Money tab (#76) join the tabs above, not this one.
  return (
    <>
      {card.source !== null && (
        <dl className="grid grid-cols-3 gap-2 sm:gap-4">
          <StatCard icon={Eye} label={`${NETWORK} views`} hint={`Last ${period} days`}>
            {card.views === null ? <Missing /> : numbers.format(card.views)}
          </StatCard>
          <StatCard icon={TrendingUp} label="Views trend" hint={card.change === null ? card.verdict.reason : `Against the ${period} days before`}>
            <Change value={card.change} />
          </StatCard>
          <StatCard icon={Users} label="Net subscribers" hint={card.net_subscribers === null ? 'Needs Google connected.' : `Last ${period} days`}>
            <NetSubscribers value={card.net_subscribers} />
          </StatCard>
        </dl>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="min-w-0 p-4">
          <Views card={card} period={period} />
        </Card>
        <div className="flex min-w-0 flex-col gap-4">
          {card.video && (
            <Card className="p-4">
              <MomentVideo card={card} />
            </Card>
          )}
          {card.publishing_time?.status === 'recommended' && (
            <Card className="p-4">
              <BestTime timing={card.publishing_time} />
            </Card>
          )}
        </div>
      </div>
    </>
  )
}

function NoSuchChannel() {
  return (
    <p className="mx-auto w-full max-w-6xl border-y py-4 text-muted-foreground">
      This channel does not exist or is archived.{' '}
      <a href={appHref('#/')} className="font-semibold text-foreground underline underline-offset-4">
        Go to Overview
      </a>
    </p>
  )
}

function Header({ card, act }: { card: ChannelSummary; act: Act }) {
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
    card.subscribers !== null && `${numbers.format(card.subscribers)} ${card.subscribers === 1 ? 'subscriber' : 'subscribers'}`,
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
              <p className="text-sm text-muted-foreground tabular-nums">{subtitle}</p>
            </>
          )}
        </div>
        <Button asChild variant="outline" className="order-last w-full shrink-0 sm:order-none sm:w-auto">
          <a href={appHref('#/videos')} aria-label={`All videos of ${card.name}`}>
            All videos
          </a>
        </Button>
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

function Views({ card, period }: { card: ChannelSummary; period: number }) {
  if (card.source === null) {
    return (
      <p className="text-muted-foreground">
        Figures need a YouTube account.{' '}
        <a href={appHref('#/settings')} className="underline underline-offset-2 hover:text-foreground">
          Settings
        </a>
      </p>
    )
  }
  const note = [
    card.through ? `Google figures up to ${day(card.through)}` : 'Public view counts',
    !card.views_complete && 'partial history',
  ]
    .filter(Boolean)
    .join(', ')
  return (
    <section aria-labelledby="views-title" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <h2 id="views-title" className="text-lg font-semibold">
          <a href={appHref('#/videos')} className="rounded-sm underline-offset-4 hover:underline">
            {NETWORK} views, last {period} days
          </a>
        </h2>
        <Verdict verdict={card.verdict} />
      </div>
      {card.daily_views.length > 1 ? (
        <ViewsChart points={card.daily_views} />
      ) : (
        <p className="py-4 text-muted-foreground">The daily curve needs 2 days of history.</p>
      )}
      <p className="text-sm text-muted-foreground">
        {note}.
        {card.source === 'public' && (
          <>
            {' '}
            <a href={appHref('#/settings?section=connections')} className="underline underline-offset-2 hover:text-foreground">
              Connect Google
            </a>{' '}
            for net subscribers.
          </>
        )}
      </p>
    </section>
  )
}

function MomentVideo({ card }: { card: ChannelSummary }) {
  const video = card.video
  if (!video) return null
  return (
    <section aria-labelledby="moment-title" className="flex flex-col gap-3">
      <h2 id="moment-title" className="text-lg font-semibold">
        Video of the moment
      </h2>
      <a href={appHref(`#/videos/${video.video_id}`)} className="group grid items-center gap-3 sm:grid-cols-[12rem_1fr] lg:grid-cols-1">
        {video.thumbnail_url ? (
          <img src={video.thumbnail_url} alt="" referrerPolicy="no-referrer" className="aspect-video w-full max-w-72 rounded-md bg-muted object-cover lg:max-w-none" />
        ) : (
          <span aria-hidden="true" className="hidden aspect-video rounded-md bg-muted sm:block" />
        )}
        <span className="min-w-0">
          <span className="line-clamp-2 font-semibold break-words underline-offset-4 group-hover:underline">{video.title}</span>
          <span className="block text-sm text-muted-foreground tabular-nums">{video.reason}</span>
        </span>
      </a>
    </section>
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
