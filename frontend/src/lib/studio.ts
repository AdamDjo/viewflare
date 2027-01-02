import type { GoogleState, Video } from '@/lib/api'

/** " Private figures are erased on Jan 7." when Google's access was withdrawn, else "". */
export function erasureWarning(google: GoogleState): string {
  if (!google.erase_on) return ''
  const day = new Date(google.erase_on).toLocaleDateString('en', { day: 'numeric', month: 'short' })
  return ` Private figures are erased on ${day}.`
}

/** Why a figure Google sends is not there. */
export function studioGap(video: Video, google: GoogleState | undefined): string {
  if (!google?.connected) return 'Connect Google in Settings.'
  if (google.needs_reconnect) return `Google needs to be connected again, in Settings.${erasureWarning(google)}`
  // Google sends a video's figures 1 to 2 days after release.
  return Date.now() - Date.parse(video.published_at) < 3 * 86_400_000
    ? 'Google sends this 1 to 2 days after release.'
    : "Google hasn't sent this yet."
}
