import type { ReactNode } from 'react'
import { Users } from 'lucide-react'

import { NetSubscribers } from '@/components/channel-figures'
import { ChannelLink } from '@/components/channel-link'
import { Card } from '@/components/ui/card'
import { ViewsChart } from '@/components/views-chart'
import type { Highlight, MomentVideo } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { NETWORK, numbers } from '@/lib/format'
import { cn } from '@/lib/utils'

/**
 * The top of Overview and of a channel page. With a curve, the views take two thirds and the
 * other cards stack beside them; without one, the cards share a row, so none stands half empty.
 */
export function FigureGrid({ views, curve, children }: { views: ReactNode; curve: boolean; children: ReactNode }) {
  return (
    <div className={cn('grid gap-6', curve ? 'lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : 'md:grid-cols-2 lg:grid-cols-[repeat(auto-fit,minmax(15rem,1fr))]')}>
      {views}
      <div className={curve ? 'flex min-w-0 flex-col gap-6' : 'contents'}>{children}</div>
    </div>
  )
}

/** The views of the period: the number, its change, and the daily curve across the card. */
export function ViewsCard({
  views,
  period,
  trend,
  points,
  aside,
  children,
}: {
  views: number | null
  period: number
  trend: ReactNode
  /** Empty for no curve. */
  points: [string, number][]
  /** Beside the title: the verdict. */
  aside?: ReactNode
  /** Under the curve: where the figures come from, what they leave out. */
  children?: ReactNode
}) {
  return (
    <Card offset="sm" className="flex min-w-0 flex-col p-4 sm:p-5">
      <section aria-labelledby="views-title" className="flex flex-1 flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-x-3">
          <h2 id="views-title" className="text-sm text-muted-foreground">
            <a href={appHref('#/videos')} className="rounded-sm underline-offset-4 hover:underline">
              {NETWORK} views, last {period} days
            </a>
          </h2>
          {aside}
        </div>
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          {views !== null && <p className="text-4xl font-semibold tabular-nums">{numbers.format(views)}</p>}
          {trend}
        </div>
        {points.length > 1 && <ViewsChart points={points} />}
        {children && <div className="mt-auto text-sm text-muted-foreground">{children}</div>}
      </section>
    </Card>
  )
}

export function NetCard({ value, period, note }: { value: number | null; period: number; note?: ReactNode }) {
  return (
    <Card offset="sm" className="flex min-w-0 flex-1 flex-col gap-1 p-4 sm:p-5">
      <h2 className="flex items-center gap-2 text-sm text-muted-foreground">
        <Users className="size-4 shrink-0" aria-hidden="true" />
        Net subscribers, last {period} days
      </h2>
      <p className="text-4xl font-semibold tabular-nums">
        <NetSubscribers value={value} reason="Not yet" />
      </p>
      {note && <p className="text-sm text-muted-foreground">{note}</p>}
    </Card>
  )
}

/** One conclusion about one channel, or the few words that say there is none. */
export function HighlightCard({
  label,
  found,
  period,
  quiet,
}: {
  label: string
  found: Highlight | null
  period: number
  quiet: string
}) {
  return (
    <Card offset="sm" className="flex min-w-0 flex-col gap-2 p-4 sm:p-5">
      <h2 className="text-sm text-muted-foreground">{label}</h2>
      {!found ? (
        <p className="text-muted-foreground">{quiet}</p>
      ) : (
        <>
          <p className="text-2xl leading-tight font-semibold text-balance">{found.title}</p>
          <p className="text-sm text-muted-foreground tabular-nums">
            <ChannelLink id={found.channel_id} name={found.channel} className="font-semibold text-foreground" />
            {` · ${found.previous} → ${found.value}, against the ${period} days before`}
          </p>
          {found.video_id !== null && (
            <a href={appHref(`#/videos/${found.video_id}`)} className="rounded-sm text-sm font-semibold break-words underline underline-offset-4">
              {found.video_title}
            </a>
          )}
          {found.step && <p className="text-sm">{found.step}</p>}
        </>
      )}
    </Card>
  )
}

export function MomentCard({ video, channel }: { video: MomentVideo; channel?: string }) {
  return (
    <Card offset="sm" className="min-w-0 p-4 sm:p-5">
      <section aria-labelledby="moment-title" className="flex flex-col gap-2">
        <h2 id="moment-title" className="text-sm text-muted-foreground">
          Video of the moment
        </h2>
        <a href={appHref(`#/videos/${video.video_id}`)} className="group grid grid-cols-[6rem_minmax(0,1fr)] items-start gap-x-3 gap-y-2 rounded-sm">
          {video.thumbnail_url ? (
            <img src={video.thumbnail_url} alt="" referrerPolicy="no-referrer" className="aspect-video w-full rounded-md bg-muted object-cover" />
          ) : (
            <span aria-hidden="true" className="aspect-video w-full rounded-md bg-muted" />
          )}
          <span className="line-clamp-3 min-w-0 text-sm font-semibold break-words underline-offset-4 group-hover:underline">{video.title}</span>
          <span className="col-span-2 text-sm text-muted-foreground tabular-nums">
            {channel && `${channel} · `}
            {video.reason}
          </span>
        </a>
      </section>
    </Card>
  )
}
