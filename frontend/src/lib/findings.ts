import type { InsightChannel, InsightFinding, VideoDiagnosis } from '@/lib/api'

const DIAGNOSES = {
  reach: ['YouTube showed this thumbnail more than usual.', 'YouTube showed this thumbnail less than usual.'],
  clicks: ['People clicked this thumbnail more often than usual.', 'People clicked this thumbnail less often than usual.'],
  watch: ['People watched more of this video than usual.', 'People left this video earlier than usual.'],
}
const NUMBER = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })
const PERCENT = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 1 })

/** A finding in one sentence. */
export function findingLine(finding: InsightFinding) {
  if (finding.kind !== 'best') return DIAGNOSES[finding.kind][Number(finding.action)]
  if (finding.common === 'Shorts') return 'Your strongest recent uploads tend to be Shorts.'
  if (finding.common) return `Your strongest recent uploads include ${finding.common.toLowerCase()}.`
  return finding.videos.length === 1
    ? 'One recent video is ahead of your usual views.'
    : 'These recent videos are ahead of your usual views.'
}

export function diagnosisDetail(finding: VideoDiagnosis) {
  const format = finding.format === 'shorts' ? 'Shorts' : 'long videos'
  const measure = finding.kind === 'reach' ? NUMBER : PERCENT
  const value = measure.format(finding.value)
  const typical = measure.format(finding.typical)
  const peers = `${finding.peers} other ${format} of similar age`
  if (finding.kind === 'reach') return `${value} times shown versus ${typical} across ${peers}, over the same three report days.`
  if (finding.kind === 'clicks') return `${value} clicked versus ${typical} across ${peers}, over the same three report days.`
  return `${value} watched on average versus ${typical} across ${peers}.`
}

export const usualViews = (score: number) => `${NUMBER.format(score)}× usual views at this age`

/** Why a channel has few findings or none; null when nothing needs saying. */
export function findingsNote(channel: InsightChannel): string | null {
  if (channel.studio_state === 'no_youtube') return 'Link a YouTube account in Settings to get video verdicts.'
  if (channel.studio_state === 'off') return 'Insights are off for this channel.'
  if (channel.studio_state === 'studio_off') return 'Studio metrics are off for this channel.'
  if (channel.studio_state === 'connect') return 'No video verdict yet. Click and watch figures are missing.'
  if (channel.studio_state === 'partial') return 'Some videos are missing click and watch figures.'
  return channel.findings.length ? null : 'No recent video verdicts yet.'
}
