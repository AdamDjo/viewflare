import type { InsightChannel, InsightFinding } from '@/lib/api'

const NUMBER = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })
const PERCENT = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 1 })

const usualViews = (score: number) => `${NUMBER.format(score)}× its usual views at this age`

export type Advice = {
  /** What was found. */
  finding: string
  /** The number behind it, against the channel's own usual. */
  number: string
  /** What to do next; null when the finding does not point to anything honest to do. */
  step: string | null
  videoId: number
  videoTitle: string
  /** Something to repeat, rather than to fix. */
  works: boolean
}

// [finding, next step] when below usual, then when above.
const DIAGNOSES = {
  reach: {
    below: ['YouTube shows this thumbnail less than usual.', null],
    above: ['YouTube shows this thumbnail more than usual.', null],
  },
  clicks: {
    below: ['Fewer people click this thumbnail.', 'Try a new title or thumbnail.'],
    above: ['More people click this thumbnail.', 'Reuse what this thumbnail does.'],
  },
  watch: {
    below: ['People leave this video earlier.', 'Find where they leave, and tighten that part next time.'],
    above: ['People watch more of this video.', 'See what keeps them watching, and do it again.'],
  },
} as const

/** What to repeat, only when the strong videos share something there is a choice about. */
function repeat(finding: Extract<InsightFinding, { kind: 'best' }>) {
  if (finding.common === 'Shorts') return finding.mixed ? 'Make another Short.' : null
  return finding.common ? 'Keep your next video at that length.' : null
}

/** A finding in three parts: what, the number against the usual, and the next step. */
export function adviceOf(finding: InsightFinding, shown: number[] = []): Advice | null {
  if (finding.kind === 'best') {
    // A video already the message of a card above is not said a second time.
    const video = finding.videos.find((item) => !shown.includes(item.video_id))
    if (!video) return null
    const common = finding.common === 'Shorts' ? 'Shorts' : finding.common?.toLowerCase()
    return {
      finding: common ? `Your strongest recent uploads are ${common}.` : 'A recent video is ahead of your usual views.',
      number: `The best one has ${usualViews(video.score)}.`,
      step: repeat(finding),
      videoId: video.video_id,
      videoTitle: video.title,
      works: true,
    }
  }
  const [line, step] = DIAGNOSES[finding.kind][finding.action ? 'below' : 'above']
  const measure = finding.kind === 'reach' ? NUMBER : PERCENT
  const what = { reach: 'times shown', clicks: 'click rate', watch: 'watched' }[finding.kind]
  const format = finding.format === 'shorts' ? 'Shorts' : 'long videos'
  return {
    finding: line,
    number: `${measure.format(finding.value)} ${what} against ${measure.format(finding.typical)} usually (${finding.peers} other ${format} of similar age).`,
    step,
    videoId: finding.video_id,
    videoTitle: finding.title,
    works: !finding.action,
  }
}

/** A channel's findings, without the videos in `shown`. */
export function adviceList(channel: InsightChannel, shown: number[]): Advice[] {
  return channel.findings.map((finding) => adviceOf(finding, shown)).filter((item) => item !== null)
}

/** For a channel whose only findings are already said by a card above. */
export const NOTHING_ELSE = 'No other advice for now.'

/** Why a channel has few findings or none; null when nothing needs saying. */
export function findingsNote(channel: InsightChannel): string | null {
  if (channel.studio_state === 'no_youtube') return 'Link a YouTube account in Settings to get advice.'
  if (channel.studio_state === 'off') return 'Insights are off for this channel.'
  if (channel.studio_state === 'studio_off') return 'Studio metrics are off for this channel.'
  if (channel.studio_state === 'connect') return 'No video verdict yet. Click and watch figures are missing.'
  if (channel.studio_state === 'partial') return 'Some videos are missing click and watch figures.'
  return channel.findings.length
    ? null
    : 'No advice yet. It comes once 6 videos of the same type (Short or long) and similar age can be compared.'
}
