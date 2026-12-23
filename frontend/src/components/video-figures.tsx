import { Clapperboard } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Video } from '@/lib/api'
import { duration, numbers, SCORE_MIN_PEERS, scores } from '@/lib/format'

/** The thumbnail with the length in its corner. */
export function Thumbnail({ video }: { video: Video }) {
  return (
    <span className="relative block">
      {video.thumbnail_url ? (
        <img src={video.thumbnail_url} alt="" loading="lazy" className="aspect-video w-full rounded-sm bg-muted object-cover" />
      ) : (
        <span className="flex aspect-video w-full items-center justify-center rounded-sm bg-muted">
          <Clapperboard className="size-4 text-muted-foreground" aria-hidden="true" />
        </span>
      )}
      {video.duration_seconds !== null && (
        <span className="absolute right-1 bottom-1 rounded-sm bg-black/80 px-1 text-xs leading-4 text-white">
          {duration(video.duration_seconds)}
        </span>
      )}
    </span>
  )
}

/** A figure from Google, or the reason there is none. */
export function Studio({
  value,
  connected,
  format,
}: {
  value: number | null | undefined
  connected: boolean
  format: (value: number) => string
}) {
  if (value !== null && value !== undefined) return <>{format(value)}</>
  return (
    <Unknown
      reason={
        connected
          ? 'Google has no figure yet. It arrives 1 to 2 days after release; click rate counts from the day Google was connected.'
          : 'Studio stats are missing for this channel: click-through rate, watch time and subscribers gained per video. Connect Google from Settings.'
      }
    />
  )
}

/** A figure ViewFlare can't give yet, with the reason on hover and for screen readers. */
export function Unknown({ reason }: { reason: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {/* Focusable, so keyboard users get the reason too; not a button: nothing happens on click. */}
        <span tabIndex={0} className="cursor-help text-muted-foreground">
          <span aria-hidden="true">—</span>
          <span className="sr-only">{reason}</span>
        </span>
      </TooltipTrigger>
      <TooltipContent>{reason}</TooltipContent>
    </Tooltip>
  )
}

export function Score({ video }: { video: Video }) {
  const peers = video.score_peers ?? 0
  if (video.score === null) {
    const reason =
      peers < SCORE_MIN_PEERS
        ? `Needs ${SCORE_MIN_PEERS} comparable videos tracked at the same age, ${peers} so far`
        : 'Comparable videos had no views at this age'
    return <Unknown reason={reason} />
  }
  const meaning = `${scores.format(video.score)} times the typical views of ${peers} similar videos at the same age`
  return (
    <span title={meaning}>
      <span aria-hidden="true">×{scores.format(video.score)}</span>
      <span className="sr-only">{meaning}</span>
    </span>
  )
}

/** A small line of the views over the last week, drawn to its own scale. */
export function Trend({ points }: { points: [number, number][] }) {
  if (points.length < 2) return <Unknown reason="The trend needs 3 hours of history" />
  const [start, first] = points[0]
  const [end, last] = points[points.length - 1]
  const values = points.map(([, views]) => views)
  const low = Math.min(...values)
  const range = Math.max(...values) - low
  const line = points
    .map(([time, views]) => {
      const x = 1 + (70 * (time - start)) / (end - start)
      const y = range ? 21 - (20 * (views - low)) / range : 21
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
  const hours = Math.round((end - start) / 3600)
  const span = hours < 48 ? `${hours} hours` : `${Math.round(hours / 24)} days`
  const meaning = `Views went from ${numbers.format(first)} to ${numbers.format(last)} over ${span}`
  return (
    <svg viewBox="0 0 72 22" className="h-[22px] w-[72px] overflow-visible text-muted-foreground" role="img" aria-label={meaning}>
      <title>{meaning}</title>
      <polyline points={line} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}
