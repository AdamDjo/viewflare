import { useCallback, useEffect, type ReactNode } from 'react'

import { AccountLine } from '@/components/account-line'
import { ChannelAvatar } from '@/components/channel-avatar'
import { Missing, NetSubscribers, Trend } from '@/components/channel-figures'
import { Figure, NetworkFigures } from '@/components/network-figures'
import { NetworksOff } from '@/components/networks-off'
import { Sparkline } from '@/components/sparkline'
import { Card } from '@/components/ui/card'
import { api, type Channel, type ChannelSummary, type Platform } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { day, NETWORK, numbers, PLATFORM_LABELS } from '@/lib/format'
import { useNetworkOn, usePendingInstagram } from '@/lib/networks'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { verdictTone } from '@/lib/verdict'

/**
 * One card per channel, those needing attention first; a card opens its channel's page. With
 * `network`, the channels that have it, and its figures only.
 */
export function ChannelList({ channels, period, network }: { channels: ChannelSummary[]; period: number; network?: Platform }) {
  const shown = channels.filter(
    (channel) =>
      !network || (network === 'youtube' ? channel.source !== null : channel.networks.some((item) => item.network === network)),
  )
  const noSubscribers = (!network || network === 'youtube') && shown.some((channel) => channel.source === 'public')
  // A card without YouTube shows its accounts instead of figures.
  const load = useCallback((signal: AbortSignal) => api.channels(signal), [])
  const { state, refresh } = useRequest(load, 60_000)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  const all = state.status === 'success' ? state.data : []
  usePendingInstagram(all, refresh)
  return (
    <section aria-labelledby="channels-title" className="flex flex-col gap-3">
      <h2 id="channels-title" className="sr-only">
        Channels, last {period} days
      </h2>
      {/* Up to three columns; one or two channels share the whole width. */}
      <ul className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,max(18rem,calc((100%_-_3rem)/3))),1fr))] gap-6">
        {shown.map((channel) => {
          const youtube = channel.source !== null && (!network || network === 'youtube')
          const others = channel.networks.filter((item) => !network || item.network === network)
          const several = others.length + Number(youtube) > 1
          return (
          // Several networks need the whole row to stand side by side.
          <li key={channel.id} className={cn('min-w-0', several && 'col-span-full')}>
            {/* Hover and focus press the card 2px into its offset. */}
            <Card
              offset="lg"
              className="relative flex h-full flex-col gap-3 p-4 tabular-nums transition-[translate,box-shadow] focus-within:translate-0.5 focus-within:shadow-[4px_4px_0_var(--pop)] focus-within:ring-3 focus-within:ring-ring hover:translate-0.5 hover:shadow-[4px_4px_0_var(--pop)] motion-reduce:translate-none! motion-reduce:transition-none sm:p-5"
            >
              <div className="flex items-center gap-3">
                <ChannelAvatar name={channel.name} url={channel.avatar_url} className="size-12 border-2 border-foreground text-base" />
                <div className="min-w-0 flex-1">
                  {/* The link covers the whole card. */}
                  <a href={appHref(`#/channels/${channel.id}`)} className="block truncate font-heading text-2xl leading-none font-extrabold uppercase outline-none after:absolute after:inset-0">
                    {channel.name}
                  </a>
                  <p className="truncate text-sm text-muted-foreground">
                    {[
                      youtube && channel.through && `To ${day(channel.through)}`,
                      youtube && !channel.views_complete && channel.views !== null && 'Partial history',
                      !!channel.unread_emails &&
                        `${channel.unread_emails} unread ${channel.unread_emails === 1 ? 'email' : 'emails'}`,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                </div>
              </div>
              {!youtube && others.length === 0 ? (
                <Accounts channel={all.find((item) => item.id === channel.id)} />
              ) : (
                <div className={cn('flex flex-1 flex-col', several && 'grid gap-6 sm:grid-cols-2 lg:grid-cols-3')}>
                {youtube && (
                <div className="flex flex-1 flex-col gap-3">
                  {several && <NetworkName>{PLATFORM_LABELS.youtube}</NetworkName>}
                  {channel.verdict && <VerdictLine verdict={channel.verdict} />}
                  <dl className="mt-auto grid grid-cols-2 gap-3">
                    <Figure label={`${NETWORK} views`}>{channel.views === null ? <Missing /> : numbers.format(channel.views)}</Figure>
                    <Figure label="Net subscribers">
                      <NetSubscribers value={channel.net_subscribers} reason={channel.source === 'public' ? 'Needs Google' : undefined} />
                    </Figure>
                  </dl>
                  {/* The verdict's reason already says why there is no change. */}
                  <div className="flex min-h-6 items-center">
                    {/* A rise that is ending gets no green chip. */}
                    {channel.change !== null && channel.verdict?.word !== 'Slowing lately' && (
                      <Trend value={channel.change} period={period} reason="" />
                    )}
                  </div>
                  <Sparkline points={channel.daily_views} />
                </div>
                )}
                {others.map((summary) => (
                  <div key={summary.network} className="flex flex-1 flex-col gap-3">
                    {(several || !network) && <NetworkName>{PLATFORM_LABELS[summary.network]}</NetworkName>}
                    <NetworkFigures summary={summary} />
                  </div>
                ))}
                </div>
              )}
            </Card>
          </li>
          )
        })}
      </ul>
      {noSubscribers && (
        <p className="text-sm text-muted-foreground">
          Net subscribers need{' '}
          <a href={appHref('#/settings?section=connections')} className="underline underline-offset-2 hover:text-foreground">
            Google connected
          </a>
          .
        </p>
      )}
    </section>
  )
}

function Accounts({ channel }: { channel: Channel | undefined }) {
  const on = useNetworkOn()
  if (!channel) return null
  const linked = channel.accounts.filter((account) => !account.archived_at)
  const accounts = linked.filter((account) => on(account.platform))
  if (accounts.length === 0 && linked.length > 0) return <NetworksOff accounts={linked} />
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {accounts.map((account) => (
        <AccountLine key={account.id} account={account} channel={channel} />
      ))}
      {accounts.length === 0 && <li className="text-muted-foreground">No account</li>}
    </ul>
  )
}

function NetworkName({ children }: { children: ReactNode }) {
  return <p className="font-semibold">{children}</p>
}

function VerdictLine({ verdict }: { verdict: NonNullable<ChannelSummary['verdict']> }) {
  // "No new video since Dec 7" and "Mostly one video: …" say their word themselves.
  const said = verdict.word === 'No new video' || verdict.word === 'Mostly one video'
  return (
    <p className="text-sm text-muted-foreground">
      {!said && <span className={cn('font-semibold', verdictTone(verdict.word) ?? 'text-foreground')}>{verdict.word}</span>}
      {!said && ' · '}
      {/* The word already says it is slowing. */}
      {verdict.reason.replace(' · slowing since', ' · since')}
    </p>
  )
}

