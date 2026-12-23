import { useEffect, useRef, useState } from 'react'
import { ExternalLink } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import type { CommentToAnswer } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { dates } from '@/lib/format'
import { cn } from '@/lib/utils'

export type RowChannel = { id: number; name: string; avatar_url: string | null }

/** The channel a row of a list across channels belongs to. */
export function RowChannelName({ channel }: { channel: RowChannel }) {
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5">
      <ChannelAvatar name={channel.name} url={channel.avatar_url} />
      <ChannelLink id={channel.id} name={channel.name} className="truncate font-semibold text-foreground" />
    </span>
  )
}

/** A comment's text, cut after three lines until asked for. */
function CommentText({ text }: { text: string }) {
  const [open, setOpen] = useState(false)
  const [cut, setCut] = useState(false)
  const body = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    const element = body.current
    if (!element || open) return
    // Reports once on start, then whenever the width changes the number of lines.
    const observer = new ResizeObserver(() => setCut(element.scrollHeight > element.clientHeight + 1))
    observer.observe(element)
    return () => observer.disconnect()
  }, [open, text])

  return (
    <div className="flex flex-col items-start gap-1">
      <p ref={body} className={cn('max-w-[80ch] break-words whitespace-pre-line', !open && 'line-clamp-3')}>
        {text}
      </p>
      {(cut || open) && (
        <button
          type="button"
          aria-expanded={open}
          className="rounded-sm py-0.5 text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground"
          onClick={() => setOpen(!open)}
        >
          {open ? 'Show less' : 'Show all'}
        </button>
      )}
    </div>
  )
}

/**
 * One comment waiting for an answer. `channel` names it in a list across channels; the video's
 * title is left out on the video's own page.
 */
export function CommentRow({
  comment,
  channel,
  onVideoPage = false,
}: {
  comment: CommentToAnswer
  channel?: RowChannel
  onVideoPage?: boolean
}) {
  return (
    <li className="grid gap-x-4 gap-y-2 border-b px-4 py-3 last:border-b-0 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
      <div className="flex min-w-0 flex-col gap-1">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground tabular-nums">
          {channel && <RowChannelName channel={channel} />}
          <span className="min-w-0 font-semibold break-all text-foreground">{comment.author}</span>
          <time dateTime={comment.published_at}>{dates.format(new Date(comment.published_at))}</time>
          {comment.is_question && (
            <span className="rounded-full bg-pop/25 px-2 py-0.5 text-xs font-bold text-foreground">Question</span>
          )}
        </p>
        <CommentText text={comment.text} />
        {!onVideoPage && (
          <p className="text-sm break-words text-muted-foreground">
            On{' '}
            {comment.video_id === null ? (
              comment.video_title || 'a video ViewFlare no longer has'
            ) : (
              <a href={appHref(`#/videos/${comment.video_id}`)} className="rounded-sm underline underline-offset-4 hover:text-foreground">
                {comment.video_title}
              </a>
            )}
          </p>
        )}
      </div>
      <Button asChild variant="outline" className="justify-self-start">
        <a href={comment.url} target="_blank" rel="noreferrer">
          Reply in Studio
          <ExternalLink aria-hidden="true" />
        </a>
      </Button>
    </li>
  )
}
