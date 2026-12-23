import type { ChangeCtr, VideoChange } from '@/lib/api'
import { dates, rate } from '@/lib/format'

function Ctr({ ctr }: { ctr: ChangeCtr }) {
  if (ctr.status !== 'ok' || ctr.before === null || ctr.after === null) return <>Click rate: not enough data yet.</>
  return (
    <>
      Click rate{' '}
      <span className="font-semibold text-foreground tabular-nums">
        {rate(ctr.before)} → {rate(ctr.after)}
      </span>{' '}
      ({ctr.days} {ctr.days === 1 ? 'day' : 'days'} each side)
    </>
  )
}

/** A video's title and thumbnail changes, latest first, with the click rate around each. */
export function ChangeLog({ changes }: { changes: VideoChange[] }) {
  return (
    <ul className="text-sm">
      {changes.map((change) => (
        <li key={change.id} className="flex flex-col gap-1 border-b py-3 first:pt-0 last:border-b-0">
          <p>
            <span className="font-semibold">{change.field === 'title' ? 'Title' : 'Thumbnail'}</span>
            <span className="text-muted-foreground"> · {dates.format(new Date(change.detected_at))}</span>
          </p>
          {change.field === 'title' ? (
            <p className="break-words">
              <span className="text-muted-foreground line-through">{change.old_value}</span> → {change.new_value}
            </p>
          ) : (
            <div className="flex items-center gap-2">
              <img src={change.old_value} alt="Old thumbnail" loading="lazy" className="aspect-video w-28 rounded-sm bg-muted object-cover" />
              <span aria-hidden="true">→</span>
              <img src={change.new_value} alt="New thumbnail" loading="lazy" className="aspect-video w-28 rounded-sm bg-muted object-cover" />
            </div>
          )}
          <p className="text-muted-foreground">
            <Ctr ctr={change.ctr} />
          </p>
        </li>
      ))}
    </ul>
  )
}
