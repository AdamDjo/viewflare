import { AdviceBody } from '@/components/advice'
import { Card } from '@/components/ui/card'
import type { InsightChannel } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { adviceList, findingsNote, NOTHING_ELSE, type Advice } from '@/lib/findings'

/** Everything the figures say about one channel's recent videos: what to fix, what works. */
export function Findings({ channel, shown }: { channel: InsightChannel; /** Videos the page already speaks of. */ shown: number[] }) {
  const advice = adviceList(channel, shown)
  const note = findingsNote(channel) ?? (advice.length ? null : NOTHING_ELSE)
  return (
    <>
      <p className="text-sm text-muted-foreground">YouTube videos of the last 30 days.</p>
      {note && (
        <p className="text-muted-foreground">
          {note}
          {(channel.studio_state === 'connect' || channel.studio_state === 'partial') && (
            <>
              {' '}
              <a className="font-semibold text-foreground underline underline-offset-4" href={appHref('#/settings?section=connections')}>
                Open Connections
              </a>
            </>
          )}
        </p>
      )}
      <Group title="To improve" advice={advice.filter((item) => !item.works)} />
      <Group title="What works" advice={advice.filter((item) => item.works)} />
    </>
  )
}

function Group({ title, advice }: { title: string; advice: Advice[] }) {
  if (advice.length === 0) return null
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      <ul className="grid gap-4 lg:grid-cols-2 [&>li:only-child]:col-span-full">
        {advice.map((item) => (
          <li key={item.finding + item.videoId} className="min-w-0">
            <Card className="flex h-full p-4">
              <AdviceBody advice={item} />
            </Card>
          </li>
        ))}
      </ul>
    </section>
  )
}
