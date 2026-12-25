import { useCallback, useEffect, type ReactNode } from 'react'

import { AccountLine } from '@/components/account-line'
import { ChannelAvatar } from '@/components/channel-avatar'
import { Missing, NetSubscribers, Trend } from '@/components/channel-figures'
import { Sparkline } from '@/components/sparkline'
import { Card } from '@/components/ui/card'
import { api, type Channel, type ChannelSummary } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { day, NETWORK, numbers } from '@/lib/format'
import { usePendingInstagram } from '@/lib/networks'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { verdictTone } from '@/lib/verdict'

/** One card per channel, those needing attention first; a card opens its channel's page. */
export function ChannelList({ channels, period }: { channels: ChannelSummary[]; period: number }) {
  const noSubscribers = channels.some((channel) => channel.source === 'public')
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
        {channels.map((channel) => (
          <li key={channel.id} className="min-w-0">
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
                      channel.through && `To ${day(channel.through)}`,
                      !channel.views_complete && channel.views !== null && 'Partial history',
                      !!channel.unread_emails &&
                        `${channel.unread_emails} unread ${channel.unread_emails === 1 ? 'email' : 'emails'}`,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                </div>
              </div>
              {channel.source === null ? (
                <Accounts channel={all.find((item) => item.id === channel.id)} />
              ) : (
                <>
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
                </>
              )}
            </Card>
          </li>
        ))}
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
  if (!channel) return null
  const accounts = channel.accounts.filter((account) => !account.archived_at)
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {accounts.map((account) => (
        <AccountLine key={account.id} account={account} channel={channel} />
      ))}
      {accounts.length === 0 && <li className="text-muted-foreground">No account</li>}
    </ul>
  )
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

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold">{children}</dd>
    </div>
  )
}
