import { useCallback } from 'react'
import { ChevronRight } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { api, type ChangeCtr, type VideoChange } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'

// Same rhythm as the videos: the hourly update may have found a change since.
const RELOAD_MS = 60_000
const dates = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric' })
const rates = new Intl.NumberFormat('en', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const percent = (ratio: number) => `${rates.format(ratio * 100)}%`

function Ctr({ ctr }: { ctr: ChangeCtr }) {
  if (ctr.status === 'no_studio') return <>Connect Google in Settings to see the click-through rate.</>
  if (ctr.status === 'not_enough_data' || ctr.before === null || ctr.after === null)
    return <>Click-through rate: not enough data yet.</>
  return (
    <>
      Click-through rate{' '}
      <span className="font-semibold text-foreground tabular-nums">
        {percent(ctr.before)} → {percent(ctr.after)}
      </span>{' '}
      ({ctr.days} {ctr.days === 1 ? 'day' : 'days'} each side)
    </>
  )
}

function Change({ change }: { change: VideoChange }) {
  return (
    <li className="flex flex-col gap-1 border-b px-4 py-3 last:border-b-0">
      <p>
        <span className="font-semibold text-foreground">{change.field === 'title' ? 'Title' : 'Thumbnail'}</span>
        {' · '}
        {dates.format(new Date(change.detected_at))}
        {' · '}
        <a href={appHref(`#/videos/${change.video_id}`)} className="underline-offset-2 hover:underline">
          {change.video_title}
        </a>
      </p>
      {change.field === 'title' ? (
        <p className="break-words">
          <span className="line-through">{change.old_value}</span> → <span className="text-foreground">{change.new_value}</span>
        </p>
      ) : (
        <div className="flex items-center gap-2">
          <img src={change.old_value} alt="Old thumbnail" loading="lazy" className="aspect-video w-28 rounded-sm bg-muted object-cover" />
          <span aria-hidden="true">→</span>
          <img src={change.new_value} alt="New thumbnail" loading="lazy" className="aspect-video w-28 rounded-sm bg-muted object-cover" />
        </div>
      )}
      <p>
        <Ctr ctr={change.ctr} />
      </p>
    </li>
  )
}

/** The latest title and thumbnail changes, folded away; shown only once there is one. */
export function ChangeLog({ channelId }: { channelId?: number }) {
  const load = useCallback((signal: AbortSignal) => api.changes(signal), [])
  const { state } = useRequest(load, RELOAD_MS)
  if (state.status !== 'success') return null
  const channels = state.data.channels.filter((channel) => channelId === undefined || channel.id === channelId)
  if (channels.length === 0) return null
  const total = channels.reduce((sum, channel) => sum + channel.changes.length, 0)
  return (
    <details className="group text-sm text-muted-foreground">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded-sm font-medium hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden="true" />
        Latest title and thumbnail changes ({total})
      </summary>
      <div className="flex flex-col gap-4 pt-2 pl-5">
        {channels.map((channel) => (
          <section key={channel.id}>
            {channels.length > 1 && <h3 className="mb-1 font-semibold text-foreground"><ChannelLink id={channel.id} name={channel.name} /></h3>}
            <ul className="overflow-hidden rounded-lg border bg-card">
              {channel.changes.map((change) => (
                <Change key={change.id} change={change} />
              ))}
            </ul>
          </section>
        ))}
      </div>
    </details>
  )
}
