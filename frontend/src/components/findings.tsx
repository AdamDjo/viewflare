import { ChevronRight } from 'lucide-react'

import type { InsightChannel, InsightFinding } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { diagnosisDetail, findingLine, findingsNote, usualViews } from '@/lib/findings'
import { cn } from '@/lib/utils'

const LINK = 'font-semibold underline underline-offset-4'

/** Everything the figures say about one channel's recent videos, each with its proof. */
export function Findings({ channel }: { channel: InsightChannel }) {
  const note = findingsNote(channel)
  return (
    <section aria-labelledby="findings-title" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="findings-title" className="text-lg font-semibold">
          What the figures say
        </h2>
        <p className="text-sm text-muted-foreground">Videos of the last 30 days</p>
      </div>
      {note && (
        <p className="border-y py-4 text-muted-foreground">
          {note}
          {(channel.studio_state === 'connect' || channel.studio_state === 'partial') && (
            <>
              {' '}
              <a className={LINK} href={appHref('#/settings?section=connections')}>
                Open Connections
              </a>
            </>
          )}
        </p>
      )}
      {channel.findings.length > 0 && (
        <ul className="divide-y border-y">
          {channel.findings.map((finding) => (
            <li key={finding.kind === 'best' ? finding.kind : finding.url}>
              <Finding finding={finding} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Finding({ finding }: { finding: InsightFinding }) {
  const best = finding.kind === 'best'
  return (
    <details className="group">
      <summary className="flex min-h-11 cursor-pointer list-none items-start gap-3 py-3 hover:bg-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRight className="mt-1 size-4 shrink-0 text-muted-foreground group-open:rotate-90" aria-hidden="true" />
        <span className="min-w-0 break-words">
          <span className={cn('block font-semibold', !best && finding.action && 'text-destructive')}>{findingLine(finding)}</span>
          {!best && <span className="block text-sm text-muted-foreground">{finding.title}</span>}
        </span>
      </summary>
      <div className="space-y-2 pb-3 pl-7 text-sm tabular-nums">
        {best ? (
          <ul className="space-y-2">
            {finding.videos.map((video) => (
              <li key={video.url} className="break-words">
                <a className={LINK} href={appHref(`#/videos/${video.video_id}`)}>
                  {video.title}
                </a>{' '}
                <span className="text-muted-foreground">{usualViews(video.score)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <>
            <p>{diagnosisDetail(finding)}</p>
            <a className={LINK} href={appHref(`#/videos/${finding.video_id}`)}>
              Open video
            </a>
          </>
        )}
      </div>
    </details>
  )
}
