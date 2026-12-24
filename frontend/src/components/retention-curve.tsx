import { useId } from 'react'
import { Area, AreaChart, CartesianGrid, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import type { RetentionCurve } from '@/lib/api'
import { duration, percents } from '@/lib/format'

/** A moment of the video as a clock (1:12), or as a share when its length is unknown. */
function moment(at: number, seconds: number | null) {
  return seconds ? duration(Math.round(at * seconds)) : `${percents.format(at)} in`
}

/** Google's rank against videos of a similar length, in words. */
function comparison(relative: number | null) {
  if (relative === null) return null
  if (relative >= 0.6) return 'Holds viewers better than most videos this long.'
  if (relative <= 0.4) return 'Holds viewers less than most videos this long.'
  return 'Holds viewers like most videos this long.'
}

/** Where viewers leave: the share still watching along the video, its biggest drop marked. */
export function Retention({ curve, seconds, compared = true }: { curve: RetentionCurve; seconds: number | null; compared?: boolean }) {
  const data = curve.points.map(([at, watching]) => ({ at, watching }))
  const drop = curve.biggest_drop
  const dropPoint = drop && data.find((point) => point.at === drop.at)
  const gradient = `retention-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const summary = drop
    ? `Biggest drop at ${moment(drop.at, seconds)}: ${percents.format(drop.fall)} leave.`
    : 'No clear drop.'
  // Round steps; replays can lift the start past 100%.
  const peak = Math.max(1, ...data.map((point) => point.watching))
  const step = peak > 1 ? 0.5 : 0.25
  const shares = Array.from({ length: Math.ceil(peak / step) + 1 }, (_, index) => index * step)
  const tick = { fill: 'var(--muted-foreground)', fontSize: 12 }
  return (
    <div className="flex flex-col gap-2">
      <p>
        {summary} {compared && <span className="text-muted-foreground">{comparison(curve.relative)}</span>}
      </p>
      <div role="img" aria-label={`Share of viewers still watching along the video. ${summary}`} className="h-52 tabular-nums">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor="var(--foreground)" stopOpacity={0.12} />
                <stop offset="1" stopColor="var(--foreground)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis
              dataKey="at"
              type="number"
              domain={[0, 1]}
              ticks={[0, 0.25, 0.5, 0.75, 1]}
              tickFormatter={(at: number) => moment(at, seconds)}
              tick={tick}
              tickLine={false}
              axisLine={{ stroke: 'var(--border)' }}
            />
            <YAxis
              width={44}
              domain={[0, shares[shares.length - 1]]}
              ticks={shares}
              tickFormatter={(share: number) => percents.format(share)}
              tick={tick}
              tickLine={false}
              axisLine={false}
            />
            <Tooltip
              cursor={{ stroke: 'var(--muted-foreground)' }}
              isAnimationActive={false}
              content={({ active, payload }) => {
                const point = payload?.[0]?.payload as { at: number; watching: number } | undefined
                return active && point ? (
                  <p className="rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground">
                    <strong>{percents.format(point.watching)}</strong> watching at {moment(point.at, seconds)}
                  </p>
                ) : null
              }}
            />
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
              <ReferenceDot x={dropPoint.at} y={dropPoint.watching} r={4} fill="var(--foreground)" stroke="var(--background)" strokeWidth={2} />
            )}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
