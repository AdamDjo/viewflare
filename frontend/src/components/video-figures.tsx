import { useState } from 'react'
import { Clapperboard } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Video } from '@/lib/api'
import { duration, numbers } from '@/lib/format'
import { cn } from '@/lib/utils'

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

/** A figure that is not there; the page says why once. */
export function Missing() {
  return (
    <span className="text-muted-foreground">
      <span aria-hidden="true">–</span>
      <span className="sr-only">not available</span>
    </span>
  )
}

/** The verdict in a word or two; its reason on hover, focus or tap. */
export function Verdict({ verdict, className }: { verdict: Video['verdict']; className?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <button
          type="button"
          // A tap has no hover: it must open the reason, where the tooltip would close.
          onPointerDown={(event) => event.preventDefault()}
          onClick={(event) => {
            event.preventDefault()
            setOpen(true)
          }}
          className={cn(
            'rounded-full border border-border px-2.5 py-0.5 text-sm font-semibold whitespace-nowrap hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring',
            verdict.word === 'Rising' && 'text-rising',
            verdict.word === 'Too early' && 'font-normal text-muted-foreground',
            className,
          )}
        >
          {verdict.word}
          <span className="sr-only">: {verdict.reason}</span>
        </button>
      </TooltipTrigger>
      <TooltipContent>{verdict.reason}</TooltipContent>
    </Tooltip>
  )
}

/** A small line of the views over the last week, drawn to its own scale; nothing before 3 hours of history. */
export function Trend({ points }: { points: [number, number][] }) {
  if (points.length < 2) return null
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
