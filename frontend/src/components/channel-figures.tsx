import { useState, type ReactNode } from 'react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { ChannelSummary } from '@/lib/api'
import { gains } from '@/lib/format'
import { cn } from '@/lib/utils'

const percents = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 0 })

/** A figure that is not there; the page says why once. */
export function Missing() {
  return (
    <span className="text-muted-foreground">
      <span aria-hidden="true">–</span>
      <span className="sr-only">not available</span>
    </span>
  )
}

/** The change against the period before; falling is told by the arrow, not by a colour. */
export function Change({ value }: { value: number | null }) {
  if (value === null) return <Missing />
  return (
    <span className={cn('font-semibold', value > 0 && 'text-rising')}>
      <span aria-hidden="true">{value > 0 ? '▲ ' : value < 0 ? '▼ ' : ''}</span>
      <span className="sr-only">{value > 0 ? 'up ' : value < 0 ? 'down ' : ''}</span>
      {percents.format(Math.abs(value))}
    </span>
  )
}

export function NetSubscribers({ value }: { value: number | null }) {
  return value === null ? <Missing /> : <>{gains.format(value)}</>
}

/** One large figure with its label, inside a `dl`. */
export function Total({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold">{children}</dd>
    </div>
  )
}

/** The verdict in a word or two; its reason on hover, focus or tap. */
export function Verdict({ verdict, className }: { verdict: ChannelSummary['verdict']; className?: string }) {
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
            'relative z-10 rounded-full border border-border px-2.5 py-0.5 text-sm font-semibold whitespace-nowrap hover:bg-muted',
            verdict.word === 'Growing' && 'text-rising',
            (verdict.word === 'Too early' || verdict.word === 'No YouTube') && 'text-muted-foreground',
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
