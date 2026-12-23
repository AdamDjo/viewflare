import type { ReactNode } from 'react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Change, Missing, NetSubscribers, Verdict } from '@/components/channel-figures'
import { Sparkline } from '@/components/sparkline'
import { Card } from '@/components/ui/card'
import type { ChannelSummary } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { day, NETWORK, numbers } from '@/lib/format'

/** One card per channel, those needing attention first; a card opens its channel's page. */
export function ChannelList({ channels, period }: { channels: ChannelSummary[]; period: number }) {
  const noSubscribers = channels.some((channel) => channel.source === 'public')
  return (
    <section aria-labelledby="channels-title" className="flex flex-col gap-3">
      <h2 id="channels-title" className="sr-only">
        Channels, last {period} days
      </h2>
      <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {channels.map((channel) => (
          <li key={channel.id} className="min-w-0">
            <Card className="relative flex h-full flex-col gap-4 p-4 tabular-nums hover:border-foreground/40">
              <div className="flex items-center gap-3">
                <ChannelAvatar name={channel.name} url={channel.avatar_url} className="size-11 text-base" />
                <div className="min-w-0 flex-1">
                  {/* The link covers the whole card. */}
                  <a href={appHref(`#/channels/${channel.id}`)} className="block truncate text-lg font-semibold after:absolute after:inset-0">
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
                <Verdict verdict={channel.verdict} className="self-start" />
              </div>
              <dl className="grid grid-cols-3 gap-2">
                <Figure label={`${NETWORK} views`}>{channel.views === null ? <Missing /> : numbers.format(channel.views)}</Figure>
                <Figure label="Trend">
                  <Change value={channel.change} />
                </Figure>
                <Figure label="Net subs">
                  <NetSubscribers value={channel.net_subscribers} reason={channel.source === 'public' ? 'Needs Google' : undefined} />
                </Figure>
              </dl>
              <Sparkline points={channel.daily_views} />
              <p className="mt-auto text-sm text-muted-foreground">{channel.verdict.reason}</p>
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

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-xl font-semibold">{children}</dd>
    </div>
  )
}
