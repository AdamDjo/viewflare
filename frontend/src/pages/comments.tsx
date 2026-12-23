import { useCallback } from 'react'
import { ExternalLink, MessageSquareText } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type CommentChannel, type CommentToAnswer } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { ApiError } from '@/pages/overview'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000
const dates = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric' })
const plural = (count: number, noun: string) => `${count} ${noun}${count === 1 ? '' : 's'}`

/** One comment waiting for an answer; its video's title is left out on the video's own page. */
export function CommentRow({ comment, onVideoPage = false }: { comment: CommentToAnswer; onVideoPage?: boolean }) {
  return (
    <li className="grid gap-x-4 gap-y-2 border-b px-4 py-3 last:border-b-0 hover:bg-muted min-[761px]:grid-cols-[1fr_auto] min-[761px]:items-start">
      <div className="min-w-0">
        <p className="text-sm text-muted-foreground">
          {comment.is_question && (
            <span className="mr-2 rounded-full bg-pop/25 px-2 py-0.5 text-xs font-bold text-foreground">Question</span>
          )}
          <span className="font-semibold text-foreground">{comment.author}</span>
          {' · '}
          {dates.format(new Date(comment.published_at))}
          {!onVideoPage && ' · on '}
          {onVideoPage ? null : comment.video_id === null ? (
            <span className="italic">{comment.video_title}</span>
          ) : (
            <a href={appHref(`#/videos/${comment.video_id}`)} className="rounded-sm italic underline-offset-2 hover:underline">
              {comment.video_title}
            </a>
          )}
        </p>
        <p className={cn('mt-1 break-words whitespace-pre-line', comment.is_question && 'font-semibold')}>{comment.text}</p>
      </div>
      <Button asChild variant={comment.is_question ? 'default' : 'outline'} className="justify-self-start">
        <a href={comment.url} target="_blank" rel="noreferrer">
          Reply in Studio
          <ExternalLink aria-hidden="true" />
        </a>
      </Button>
    </li>
  )
}

function ChannelSection({ channel }: { channel: CommentChannel }) {
  const hidden = channel.total - channel.comments.length
  return (
    <section aria-labelledby={`comments-${channel.id}`} className="mb-8">
      <h2 id={`comments-${channel.id}`} className="font-heading mb-1 text-2xl leading-none font-extrabold uppercase">
        <ChannelLink id={channel.id} name={channel.name} />
      </h2>
      {!channel.enabled ? (
        <p className="text-sm text-muted-foreground">Switched off for this channel. Turn it back on in Settings.</p>
      ) : (
        <>
          <p className="mb-3 text-sm text-muted-foreground">
            {channel.total === 0
              ? channel.synced_at
                ? 'Nothing to answer.'
                : 'Not fetched yet. Comments arrive with the next refresh.'
              : `${plural(channel.total, 'comment')} to answer from any date, ${plural(channel.questions, 'question')} among them.`}
          </p>
          {channel.error && (
            <p role="alert" className="mb-3 text-sm text-warning">
              The last fetch failed: {channel.error}
            </p>
          )}
          {channel.comments.length > 0 && (
            <ul className="overflow-hidden rounded-lg border bg-card">
              {channel.comments.map((comment) => (
                <CommentRow key={comment.id} comment={comment} />
              ))}
            </ul>
          )}
          {hidden > 0 && <p className="mt-2 text-sm text-muted-foreground">And {plural(hidden, 'more comment')}.</p>}
        </>
      )}
    </section>
  )
}

export function CommentsPage({ channel: only }: { channel?: number }) {
  const load = useCallback((signal: AbortSignal) => api.comments(signal), [])
  const { state, reload } = useRequest(load, RELOAD_MS)

  if (state.status === 'loading') return <Skeleton className="mx-auto h-64 w-full max-w-5xl" />
  if (state.status === 'error') return <ApiError onRetry={reload} />
  const channels = state.data.channels.filter((channel) => only === undefined || channel.id === only)
  if (channels.length === 0) {
    return (
      <p className="mx-auto flex w-full max-w-5xl items-center gap-2 rounded-lg border bg-card p-5 text-muted-foreground">
        <MessageSquareText className="size-5" aria-hidden="true" />
        {only === undefined
          ? 'Add a channel with a YouTube link to see its comments here.'
          : 'This channel has no YouTube account, so no comments.'}
      </p>
    )
  }
  return (
    <div className="mx-auto w-full max-w-5xl">
      {channels.map((channel) => (
        <ChannelSection key={channel.id} channel={channel} />
      ))}
    </div>
  )
}
