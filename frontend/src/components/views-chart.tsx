import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { day, numbers } from '@/lib/format'

const compact = new Intl.NumberFormat('en', { notation: 'compact' })
const TICK = { fill: 'var(--muted-foreground)', fontSize: 12 }

/** Views gained day by day: one series, so the heading above it names it. */
export function ViewsChart({ points }: { points: [string, number][] }) {
  const data = points.map(([date, views]) => ({ date, views }))
  return (
    <>
      {/* Fills the height the card has left, never under 12rem. */}
      <div className="relative min-h-48 flex-1 tabular-nums">
        <div className="absolute inset-0">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} title="Views per day">
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis
              dataKey="date"
              tickFormatter={day}
              tick={TICK}
              tickLine={false}
              axisLine={{ stroke: 'var(--border)' }}
              minTickGap={40}
            />
            <YAxis
              width={40}
              tickCount={3}
              allowDecimals={false}
              tickFormatter={(value: number) => compact.format(value)}
              tick={TICK}
              tickLine={false}
              axisLine={false}
            />
            <Tooltip
              cursor={{ stroke: 'var(--muted-foreground)' }}
              isAnimationActive={false}
              content={({ active, payload }) => {
                const point = payload?.[0]?.payload as (typeof data)[number] | undefined
                if (!active || !point) return null
                return (
                  <p className="rounded-md border bg-popover px-3 py-1.5 text-sm text-popover-foreground">
                    <b className="font-semibold">{numbers.format(point.views)}</b> views · {day(point.date)}
                  </p>
                )
              }}
            />
            <Area
              dataKey="views"
              type="linear"
              stroke="var(--foreground)"
              strokeWidth={2}
              fill="var(--pop)"
              fillOpacity={0.18}
              activeDot={{ r: 4, stroke: 'var(--card)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
        </div>
      </div>
      <table className="sr-only">
        <caption>Views per day</caption>
        <tbody>
          {data.map((point) => (
            <tr key={point.date}>
              <th scope="row">{day(point.date)}</th>
              <td>{numbers.format(point.views)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
