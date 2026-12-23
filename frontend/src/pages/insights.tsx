import { ChevronRight, TriangleAlert } from 'lucide-react'

import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type InsightChannel, type InsightFinding, type VideoDiagnosis } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

const STATUS = { growing: 'Growing', early: 'Too early to judge', watch: 'Keep an eye on it' }
const DIAGNOSES = {
  reach: ['YouTube showed this thumbnail more than usual.', 'YouTube showed this thumbnail less than usual.'],
  clicks: ['People clicked this thumbnail more often than usual.', 'People clicked this thumbnail less often than usual.'],
  watch: ['People watched more of this video than usual.', 'People left this video earlier than usual.'],
}
const NUMBER = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })
const PERCENT = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 1 })
const LINK = 'font-bold underline decoration-pop decoration-2 underline-offset-4'

export function InsightsPage({ channel: only }: { channel?: number }) {
  const { state, reload } = useRequest(api.insights, 60_000)
  if (state.status === 'loading') return <Skeleton className="mx-auto h-40 w-full max-w-7xl" />
  if (state.status === 'error') {
    return (
      <div role="alert" className="mx-auto flex w-full max-w-7xl flex-wrap items-center gap-3">
        <p>Insights could not be loaded.</p>
        <Button size="sm" variant="outline" onClick={reload}>Try again</Button>
      </div>
    )
  }
  if (state.data.channels.length === 0) {
    return (
      <div className="mx-auto flex w-full max-w-7xl flex-wrap items-center gap-3 rounded-xl border bg-card p-5">
        <p>Add a channel to see how its videos are doing.</p>
        <Button asChild size="sm" variant="outline"><a href={appHref('#/settings')}>Open Settings</a></Button>
      </div>
    )
  }
  const channels = state.data.channels.filter((channel) => only === undefined || channel.id === only)
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-3">
      <p className="text-sm text-muted-foreground">Videos of the last 30 days.</p>
      <div className="grid grid-cols-1 items-start gap-4 min-[900px]:grid-cols-2">
        {channels.map((channel) => <ChannelCard key={channel.id} channel={channel} />)}
      </div>
    </div>
  )
}

function ChannelCard({ channel }: { channel: InsightChannel }) {
  const hasConnectionProblem = channel.studio_state === 'connect' || channel.studio_state === 'partial'
  return (
    <article aria-labelledby={`insight-channel-${channel.id}`} className="min-w-0 overflow-hidden rounded-xl border bg-card">
      <header className="flex items-center gap-3 px-4 py-4 sm:px-5">
        {channel.avatar_url ? (
          <img alt="" src={channel.avatar_url} referrerPolicy="no-referrer" className="size-12 shrink-0 rounded-full border-2 border-foreground object-cover" />
        ) : (
          <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center rounded-full border-2 border-foreground font-heading text-xl font-extrabold uppercase">
            {channel.name.slice(0, 1)}
          </span>
        )}
        <div className="min-w-0">
          <h2 id={`insight-channel-${channel.id}`} className="font-heading text-2xl leading-none font-extrabold break-words uppercase">
            <ChannelLink id={channel.id} name={channel.name} />
          </h2>
          {channel.studio_state !== 'off' && (
            <p className="mt-1 text-sm font-semibold text-muted-foreground">{STATUS[channel.state]}</p>
          )}
        </div>
      </header>
      {hasConnectionProblem && (
        <div className="flex items-start gap-2 border-t px-4 py-3 text-sm sm:px-5">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />
          <p>
            {channel.studio_state === 'partial'
              ? 'Some videos are missing click and watch figures.'
              : 'No video verdict yet. Click and watch figures are missing.'}{' '}
            <a className={LINK} href={appHref('#/settings?section=connections')}>Open Connections</a>
          </p>
        </div>
      )}
      {channel.studio_state === 'no_youtube' && <ChannelNote>Link a YouTube account in Settings to get video verdicts.</ChannelNote>}
      {channel.studio_state === 'off' && <ChannelNote>Insights are off for this channel.</ChannelNote>}
      {channel.studio_state === 'studio_off' && <ChannelNote>Studio metrics are off for this channel.</ChannelNote>}
      {channel.studio_state === 'ready' && !channel.findings.length && (
        <ChannelNote>No recent video verdicts yet.</ChannelNote>
      )}
      {channel.findings.length > 0 && (
        <ul className="divide-y border-t">
          {channel.findings.map((finding) => (
            <li key={finding.kind === 'best' ? finding.kind : finding.url}>
              <Finding finding={finding} />
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}

function ChannelNote({ children }: { children: string }) {
  return <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">{children}</p>
}

function Finding({ finding }: { finding: InsightFinding }) {
  const best = finding.kind === 'best'
  const verdict = best ? strongestLine(finding) : DIAGNOSES[finding.kind][Number(finding.action)]
  return (
    <details className="group">
      <summary className="flex min-h-11 cursor-pointer list-none items-start gap-3 px-4 py-3 text-sm hover:bg-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring sm:px-5 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground group-open:rotate-90" aria-hidden="true" />
        <span className="min-w-0 break-words">
          <span className={cn('block font-bold', !best && finding.action && 'text-destructive')}>{verdict}</span>
          {!best && <span className="block text-muted-foreground">{finding.title}</span>}
        </span>
      </summary>
      <div className="space-y-2 bg-muted/50 px-5 pt-1.5 pb-3 text-sm tabular-nums sm:px-12">
        {best ? (
          <ul className="space-y-2">
            {finding.videos.map((video) => (
              <li key={video.url} className="break-words">
                <a className={LINK} href={appHref(`#/videos/${video.video_id}`)}>{video.title}</a>{' '}
                <span className="text-muted-foreground">{NUMBER.format(video.score)}× usual views at this age</span>
              </li>
            ))}
          </ul>
        ) : (
          <>
            <p>{diagnosisDetail(finding)}</p>
            <a className={LINK} href={appHref(`#/videos/${finding.video_id}`)}>Open video</a>
          </>
        )}
      </div>
    </details>
  )
}

function diagnosisDetail(finding: VideoDiagnosis) {
  const format = finding.format === 'shorts' ? 'Shorts' : 'long videos'
  const measure = finding.kind === 'reach' ? NUMBER : PERCENT
  const value = measure.format(finding.value)
  const typical = measure.format(finding.typical)
  const peers = `${finding.peers} other ${format} of similar age`
  if (finding.kind === 'reach') return `${value} times shown versus ${typical} across ${peers}, over the same three report days.`
  if (finding.kind === 'clicks') return `${value} clicked versus ${typical} across ${peers}, over the same three report days.`
  return `${value} watched on average versus ${typical} across ${peers}.`
}

function strongestLine(finding: Extract<InsightFinding, { kind: 'best' }>) {
  if (finding.common === 'Shorts') return 'Your strongest recent uploads tend to be Shorts.'
  if (finding.common) return `Your strongest recent uploads include ${finding.common.toLowerCase()}.`
  return finding.videos.length === 1
    ? 'One recent video is ahead of your usual views.'
    : 'These recent videos are ahead of your usual views.'
}
