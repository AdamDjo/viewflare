import { Button } from '@/components/ui/button'
import { appHref } from '@/lib/filter'
import type { Advice } from '@/lib/findings'

/** What was found, the number behind it, the next step, and the video that proves it. */
export function AdviceBody({ advice }: { advice: Advice }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col items-start gap-1 break-words">
      <p className="font-semibold">{advice.finding}</p>
      <p className="text-sm text-muted-foreground tabular-nums">{advice.number}</p>
      {advice.step && <p>{advice.step}</p>}
      <p className="max-w-full truncate text-sm text-muted-foreground">{advice.videoTitle}</p>
      <Button asChild variant="outline" size="sm" className="mt-2">
        <a href={appHref(`#/videos/${advice.videoId}`)} aria-label={`Open video: ${advice.videoTitle}`}>
          Open video
        </a>
      </Button>
    </div>
  )
}
