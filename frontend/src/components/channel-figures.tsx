import { useState } from 'react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { ChannelSummary } from '@/lib/api'
import { gains } from '@/lib/format'
import { cn } from '@/lib/utils'
import { verdictTone } from '@/lib/verdict'

const percents = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 0 })

/** A figure that is not there, in words: a lone dash would not say why. */
export function Missing({ reason = 'Not yet' }: { reason?: string }) {
  return <span className="text-base font-normal text-muted-foreground">{reason}</span>
}

/** The change against the period before; falling is told by the arrow, not by a colour. */
export function Change({ value }: { value: number | null }) {
  if (value === null) return <Missing />
  return (
    <span className={cn('font-semibold whitespace-nowrap', value > 0 && 'text-rising')}>
      <span aria-hidden="true">{value > 0 ? '▲ ' : value < 0 ? '▼ ' : ''}</span>
      <span className="sr-only">{value > 0 ? 'up ' : value < 0 ? 'down ' : ''}</span>
      {percents.format(Math.abs(value))}
    </span>
  )
}

/** The change as a chip beside its figure, or in a few quiet words why there is none. */
export function Trend({ value, period, reason }: { value: number | null; period: number; reason: string }) {
  if (value === null) return <span className="text-sm font-normal text-muted-foreground">{reason}</span>
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-normal">
      <span className={cn('rounded-full px-2 py-0.5', value > 0 ? 'bg-rising/12' : 'bg-muted')}>
        <Change value={value} />
      </span>
      <span className="text-muted-foreground">vs its usual {period === 7 ? 'week' : `${period} days`}</span>
    </span>
  )
}

export function NetSubscribers({ value, reason }: { value: number | null; reason?: string }) {
  return value === null ? <Missing reason={reason} /> : <>{gains.format(value)}</>
}

/** The verdict in a word or two; its reason on hover, focus or tap. */
export function Verdict({ verdict, className }: { verdict: NonNullable<ChannelSummary['verdict']>; className?: string }) {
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
            verdictTone(verdict.word),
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
