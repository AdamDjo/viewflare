import type { GoogleState, Video } from '@/lib/api'

/** Why a figure Google sends is not there. */
export function studioGap(video: Video, google: GoogleState | undefined): string {
  if (!google?.connected) return 'Connect Google in Settings.'
  if (google.needs_reconnect) return 'Google needs to be connected again, in Settings.'
  // Google sends a video's figures 1 to 2 days after release.
  return Date.now() - Date.parse(video.published_at) < 3 * 86_400_000
    ? 'Google sends this 1 to 2 days after release.'
    : "Google hasn't sent this yet."
}
