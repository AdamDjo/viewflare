import type { ReactNode } from 'react'

import { Missing } from '@/components/channel-figures'
import { Sparkline } from '@/components/sparkline'
import type { Metric, NetworkSummary } from '@/lib/api'
import { numbers, PLATFORM_LABELS } from '@/lib/format'

const METRICS: { key: Metric; label: string }[] = [
  { key: 'views', label: 'Views' },
  { key: 'likes', label: 'Likes' },
  { key: 'comments', label: 'Comments' },
  { key: 'shares', label: 'Shares' },
  { key: 'saves', label: 'Saves' },
]

export function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold">{children}</dd>
    </div>
  )
}

/**
 * What one Instagram or TikTok account gained over the period. Only the metrics its network
 * gives are listed, and each curve has its own scale: networks are not measured alike.
 */
export function NetworkFigures({ summary }: { summary: NetworkSummary }) {
  const given = METRICS.filter(({ key }) => key in summary.figures)
  const short = given.some(({ key }) => summary.figures[key] === null)
  return (
    <div className="flex h-full min-w-0 flex-col gap-3 tabular-nums">
      <dl className="grid grid-cols-2 gap-3">
        <Figure label={summary.network === 'instagram' ? 'New posts' : 'New videos'}>{numbers.format(summary.posts)}</Figure>
        {given.map(({ key, label }) => {
          const value = summary.figures[key]
          return (
            <Figure key={key} label={key === 'views' ? `${PLATFORM_LABELS[summary.network]} views` : label}>
              {value == null ? <Missing /> : numbers.format(value)}
            </Figure>
          )
        })}
      </dl>
      {(short || summary.partial) && (
        <p className="text-sm text-muted-foreground">{short ? 'Not enough history yet' : 'Partial history'}</p>
      )}
      {summary.daily_views.length > 1 && (
        <div className="mt-auto">
          <Sparkline points={summary.daily_views} />
        </div>
      )}
    </div>
  )
}
