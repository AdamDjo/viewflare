import { AdviceBody } from '@/components/advice'
import { ChannelAvatar } from '@/components/channel-avatar'
import { ChannelLink } from '@/components/channel-link'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import type { ChannelSummary, InsightChannel } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { adviceList, findingsNote, NOTHING_ELSE } from '@/lib/findings'

/**
 * The one thing that matters most for each channel: what to fix before what works. A channel
 * without advice says what is missing.
 */
export function AdviceList({
  channels,
  insights,
  status,
  onRetry,
  shown,
}: {
  /** Videos the cards above already speak of. */
  shown: number[]
  channels: ChannelSummary[]
  insights: InsightChannel[]
  status: string
  onRetry: () => void
}) {
  if (status === 'loading') return <Skeleton className="h-24 w-full" />
  if (status === 'error') {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3">
        <p>Advice could not be loaded.</p>
        <Button size="sm" variant="outline" onClick={onRetry}>
          Try again
        </Button>
      </div>
    )
  }
  const rows = channels.flatMap((channel) => {
    const insight = insights.find((item) => item.id === channel.id)
    if (!insight) return []
    const advice = adviceList(insight, shown)
    const main = advice.find((item) => !item.works) ?? advice[0]
    // Beside something to fix, also what works, so it can be repeated.
    const working = main && !main.works ? advice.find((item) => item.works) : undefined
    return [{ channel, main, working, note: findingsNote(insight) ?? NOTHING_ELSE }]
  })
  const advised = rows
    .flatMap(({ main, ...row }) => (main ? [{ ...row, main }] : []))
    .sort((a, b) => Number(a.main.works) - Number(b.main.works))
  const waiting = rows.filter((row) => !row.main)
  return (
    <>
      <ul className="grid gap-4 lg:grid-cols-2 [&>li:only-child]:col-span-full">
        {advised.map(({ channel, main, working }) => (
          <li key={channel.id} className="min-w-0">
            <Card className="flex h-full flex-col gap-3 p-4">
              <Name channel={channel} />
              <AdviceBody advice={main} />
              {working && (
                <p className="border-t pt-3 text-sm break-words">
                  <span className="font-semibold">Working: </span>
                  {working.finding}{' '}
                  <a className="underline underline-offset-4" href={appHref(`#/videos/${working.videoId}`)}>
                    {working.videoTitle}
                  </a>
                </p>
              )}
            </Card>
          </li>
        ))}
      </ul>
      {waiting.length > 0 && (
        <ul className="flex flex-col gap-2">
          {waiting.map(({ channel, note }) => (
            <li key={channel.id} className="flex items-start gap-3">
              <Name channel={channel} />
              <p className="text-sm text-muted-foreground">{note}</p>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function Name({ channel }: { channel: ChannelSummary }) {
  return (
    <span className="flex shrink-0 items-center gap-2">
      <ChannelAvatar name={channel.name} url={channel.avatar_url} />
      <ChannelLink id={channel.id} name={channel.name} className="text-sm font-semibold" />
    </span>
  )
}
