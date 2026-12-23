import { useCallback, useId, useState } from 'react'
import { ChevronRight, TriangleAlert } from 'lucide-react'
import { Area, AreaChart, ReferenceDot, ReferenceLine, ResponsiveContainer, XAxis, YAxis } from 'recharts'

import { ChannelLink } from '@/components/channel-link'
import { api, type RetentionChannel, type RetentionCurve, type RetentionList, type Video } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'

// Same rhythm as the videos: the hourly update may have brought new curves.
const RELOAD_MS = 60_000
const shares = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 0 })

/** A moment of the video as a clock (1:12, 1:02:05), or as a share when its length is unknown. */
function moment(at: number, seconds: number | null) {
  if (!seconds) return `${shares.format(at)} in`
  const total = Math.round(at * seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = String(total % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}

/** Google's rank against videos of a similar length, in words. */
function comparison(relative: number | null) {
  if (relative === null) return null
  if (relative >= 0.6) return 'Holds viewers better than most videos this long'
  if (relative <= 0.4) return 'Holds viewers less than most videos this long'
  return 'Holds viewers like most videos this long'
}

function dropText(curve: RetentionCurve, seconds: number | null) {
  const drop = curve.biggest_drop
  if (!drop) return 'No clear drop'
  return `Biggest drop at ${moment(drop.at, seconds)}`
}

function Curve({ curve, title, seconds }: { curve: RetentionCurve; title: string; seconds: number | null }) {
  const data = curve.points.map(([at, watching]) => ({ at, watching }))
  const drop = curve.biggest_drop
  const dropPoint = drop && data.find((point) => point.at === drop.at)
  const gradient = `retention-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  return (
    <div role="img" aria-label={`Audience retention of ${title}. ${dropText(curve, seconds)}.`} className="h-14">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 4, right: 4, bottom: 2, left: 4 }}>
          <defs>
            <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="var(--pop)" stopOpacity={0.55} />
              <stop offset="1" stopColor="var(--pop)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis hide dataKey="at" type="number" domain={[0, 1]} />
          <YAxis hide domain={[0, (max: number) => Math.max(1, max)]} />
          {dropPoint && <ReferenceLine x={dropPoint.at} stroke="var(--muted-foreground)" strokeDasharray="3 3" />}
          <Area
            dataKey="watching"
            type="linear"
            stroke="var(--foreground)"
            strokeWidth={2}
            fill={`url(#${gradient})`}
            isAnimationActive={false}
          />
          {dropPoint && (
            <ReferenceDot
              x={dropPoint.at}
              y={dropPoint.watching}
              r={4}
              fill="var(--foreground)"
              stroke="var(--card)"
              strokeWidth={2}
            />
          )}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}

/** Why a channel shows no curves, or null when it can. */
function missing(channel: RetentionChannel) {
  if (!channel.enabled) return 'Studio metrics are off for this channel. Turn them on in Settings.'
  if (!channel.connected) return 'Connect Google in Settings to see where viewers leave.'
  if (channel.needs_reconnect) return 'Google no longer accepts this connection. Connect again in Settings.'
  return null
}

function VideoRow({ video, curve }: { video: Video; curve: RetentionCurve | null | undefined }) {
  const seconds = curve?.duration_seconds ?? video.duration_seconds
  return (
    <li className="grid grid-cols-1 items-center gap-x-4 gap-y-1 border-b px-4 py-2 last:border-b-0 min-[761px]:grid-cols-[minmax(0,1fr)_16rem_16rem]">
      <span className="truncate text-foreground" title={video.title}>
        {video.title}
      </span>
      {curve ? (
        <>
          <Curve curve={curve} title={video.title} seconds={seconds} />
          <span className="flex flex-col tabular-nums">
            <span className="text-foreground">
              {dropText(curve, seconds)}
              {curve.biggest_drop && (
                <span className="text-muted-foreground"> · {shares.format(curve.biggest_drop.fall)} leave</span>
              )}
            </span>
            {comparison(curve.relative) && <span className="text-xs">{comparison(curve.relative)}</span>}
          </span>
        </>
      ) : (
        <span className="min-[761px]:col-span-2">
          {curve === null ? 'Not enough views yet' : 'No data yet. Google shares it 1 to 2 days after release.'}
        </span>
      )}
    </li>
  )
}

function ChannelCurves({ channel, videos, showName }: { channel: RetentionChannel; videos: Video[]; showName: boolean }) {
  const reason = missing(channel)
  return (
    <section className="flex flex-col gap-3" aria-label={`Audience retention of ${channel.name}`}>
      {showName && <h3 className="font-semibold text-foreground"><ChannelLink id={channel.id} name={channel.name} /></h3>}
      {channel.error && !channel.needs_reconnect && (
        <p role="alert" className="flex items-start gap-2 text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>Couldn't update the retention curves: {channel.error.replace(/\.$/, '')}.</span>
        </p>
      )}
      {reason ? (
        <p>
          {reason}{' '}
          <a href={appHref('#/settings')} className="font-medium text-foreground underline underline-offset-2">
            Open Settings
          </a>
        </p>
      ) : (
        <ul className="overflow-hidden rounded-lg border bg-card">
          {videos.map((video) => (
            <VideoRow key={video.id} video={video} curve={channel.videos[String(video.id)]} />
          ))}
        </ul>
      )}
    </section>
  )
}

/** Where viewers leave each video on the page, from Google's retention curves; folded away. */
export function RetentionCurves({ videos }: { videos: Video[] }) {
  const ids = videos.map((video) => video.id).join(',')
  const load = useCallback(
    (signal: AbortSignal) => api.retention(ids ? ids.split(',').map(Number) : [], signal),
    [ids],
  )
  const { state } = useRequest(load, RELOAD_MS)
  // A failed reload keeps the last curves, so an open section never folds away by itself.
  const [last, setLast] = useState<RetentionList | null>(null)
  if (state.status === 'success' && state.data !== last) setLast(state.data)
  if (videos.length === 0 || last === null) return null
  const channels = last.channels
  if (channels.length === 0) return null
  return (
    <details className="group text-sm text-muted-foreground">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded-sm font-medium hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden="true" />
        Where viewers leave
      </summary>
      <div className="flex flex-col gap-6 pt-2 pl-5">
        {channels.map((channel) => (
          <ChannelCurves
            key={channel.id}
            channel={channel}
            videos={videos.filter((video) => video.channel_id === channel.id)}
            showName={channels.length > 1}
          />
        ))}
      </div>
    </details>
  )
}
