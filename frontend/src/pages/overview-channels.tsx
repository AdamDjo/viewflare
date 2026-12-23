import type { ReactNode } from 'react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Change, Missing, NetSubscribers, Verdict } from '@/components/channel-figures'
import type { ChannelSummary } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { day, numbers } from '@/lib/format'

const COLUMNS = 'sm:grid-cols-[minmax(0,1fr)_6rem_5rem_5.5rem_7rem]'

/** One row per channel, those needing attention first; a row opens its channel's page. */
export function ChannelList({ channels, period }: { channels: ChannelSummary[]; period: number }) {
  const noSubscribers = channels.some((channel) => channel.source === 'public')
  return (
    <section aria-labelledby="channels-title" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="channels-title" className="text-lg font-semibold">
          Channels
        </h2>
        <p className="text-sm text-muted-foreground">Last {period} days</p>
      </div>
      <div>
        <div aria-hidden="true" className={`hidden gap-3 pb-2 text-sm text-muted-foreground sm:grid ${COLUMNS}`}>
          <span>Channel</span>
          <span className="text-right">Views</span>
          <span className="text-right">Trend</span>
          <span className="text-right">Net subs</span>
          <span className="text-right">Verdict</span>
        </div>
        <ul className="flex flex-col">
          {channels.map((channel) => (
            <li
              key={channel.id}
              className={`relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 border-t py-3 tabular-nums last:border-b hover:bg-muted ${COLUMNS}`}
            >
              <div className="flex min-w-0 items-center gap-3">
                <ChannelAvatar name={channel.name} url={channel.avatar_url} className="size-9 text-sm" />
                <div className="min-w-0">
                  {/* The link covers the whole row. */}
                  <a href={appHref(`#/channels/${channel.id}`)} className="block truncate font-semibold after:absolute after:inset-0">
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
              <dl className="col-span-2 flex gap-5 sm:contents">
                <Figure label="Views">{channel.views === null ? <Missing /> : numbers.format(channel.views)}</Figure>
                <Figure label="Trend">
                  <Change value={channel.change} />
                </Figure>
                <Figure label="Net subs">
                  <NetSubscribers value={channel.net_subscribers} />
                </Figure>
              </dl>
              <div className="col-start-2 row-start-1 justify-self-end sm:col-start-auto sm:row-start-auto">
                <Verdict verdict={channel.verdict} />
              </div>
              {/* The reason in words, so the verdict reads without hovering. */}
              <p className="col-span-full text-sm text-muted-foreground sm:pl-12">{channel.verdict.reason}</p>
            </li>
          ))}
        </ul>
      </div>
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
    <div className="flex items-baseline gap-1.5 sm:block sm:text-right">
      <dt className="text-sm text-muted-foreground sm:sr-only">{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}
