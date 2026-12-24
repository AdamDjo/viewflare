import { useState, type ReactNode } from 'react'
import { Clapperboard } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Video } from '@/lib/api'
import { duration } from '@/lib/format'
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

/** Something to read in a few more words, on hover, focus or tap. */
export function Hint({ text, className, children }: { text: string; className?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <button
          type="button"
          // A tap has no hover: it must open the text, where the tooltip would close.
          onPointerDown={(event) => event.preventDefault()}
          onClick={(event) => {
            event.preventDefault()
            setOpen(true)
          }}
          className={cn('rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring', className)}
        >
          {children}
          <span className="sr-only">: {text}</span>
        </button>
      </TooltipTrigger>
      <TooltipContent>{text}</TooltipContent>
    </Tooltip>
  )
}

/** A figure that is not there; `why` says the reason on hover or focus. */
export function Missing({ why }: { why?: string }) {
  const dash = <span aria-hidden="true">–</span>
  if (!why) {
    return (
      <span className="text-muted-foreground">
        {dash}
        <span className="sr-only">not available</span>
      </span>
    )
  }
  return (
    <Hint text={why} className="min-w-6 text-muted-foreground">
      {dash}
    </Hint>
  )
}

/** The verdict in a word or two; its reason on hover, focus or tap. */
export function Verdict({ verdict, className }: { verdict: Video['verdict']; className?: string }) {
  // No verdict on a channel that is off.
  if (!verdict) return <span className={cn('text-sm text-muted-foreground whitespace-nowrap', className)}>Off</span>
  return (
    <Hint
      text={verdict.reason}
      className={cn(
        'rounded-full border border-border px-2.5 py-0.5 text-sm font-semibold whitespace-nowrap hover:bg-muted',
        verdict.word === 'Rising' && 'text-rising',
        verdict.word === 'Too early' && 'font-normal text-muted-foreground',
        className,
      )}
    >
      {verdict.word}
    </Hint>
  )
}
