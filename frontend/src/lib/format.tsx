import type { Platform } from '@/lib/api'

export const numbers = new Intl.NumberFormat('en')
export const gains = new Intl.NumberFormat('en', { signDisplay: 'exceptZero' })
export const percents = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 0 })
/** A click-through rate: 0.084 → "8.4%". */
export const rate = (ratio: number) =>
  new Intl.NumberFormat('en', { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(ratio)
export const dates = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric' })
const shortDays = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', timeZone: 'UTC' })
/** "2026-03-02" → "Mar 2". */
export const day = (iso: string) => shortDays.format(new Date(`${iso}T00:00:00Z`))
export const PLATFORM_LABELS: Record<Platform, string> = {
  youtube: 'YouTube',
  tiktok: 'TikTok',
  instagram: 'Instagram',
}
const MEDIA: Record<string, string> = { reel: 'Reel', carousel: 'Carousel', video: 'Video', post: 'Post' }

/** "Instagram Reel", "TikTok": what a post is, where it is not a YouTube video. */
export function postKind({ platform, media_type }: { platform: Platform; media_type: string | null }) {
  const media = platform === 'instagram' && media_type ? MEDIA[media_type] : undefined
  return media ? `${PLATFORM_LABELS[platform]} ${media}` : PLATFORM_LABELS[platform]
}

/** A count, or a muted word when the platform does not share it. */
export function count(value: number | null, missing: string) {
  return value === null ? <span className="text-muted-foreground">{missing}</span> : numbers.format(value)
}

/** 754 → "12:34", 3723 → "1:02:03". */
export function duration(seconds: number) {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = String(seconds % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}

/**
 * The network whose figures ViewFlare reads today. Each network counts a view differently, so
 * a figure names it and figures of two networks are never added up.
 */
export const NETWORK = 'YouTube'

/** "2 hours ago", "in 5 minutes". */
export function since(iso: string) {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60_000)
  const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  if (Math.abs(minutes) < 60) return relative.format(minutes, 'minute')
  if (Math.abs(minutes) < 60 * 24) return relative.format(Math.round(minutes / 60), 'hour')
  return relative.format(Math.round(minutes / (60 * 24)), 'day')
}

const clock = new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit' })

/** A moment to come, on this person's own clock: "at 14:35", "tomorrow at 09:00". */
export function when(iso: string): string {
  const moment = new Date(iso)
  const tomorrow = new Date()
  tomorrow.setDate(tomorrow.getDate() + 1)
  const time = `at ${clock.format(moment)}`
  if (moment.toDateString() === new Date().toDateString()) return time
  if (moment.toDateString() === tomorrow.toDateString()) return `tomorrow ${time}`
  return `on ${dates.format(moment)} ${time}`
}
