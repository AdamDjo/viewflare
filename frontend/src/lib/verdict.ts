import type { VerdictWord } from '@/lib/api'

/** The verdict's colour; none for a steady or quiet channel. */
export function verdictTone(word: VerdictWord) {
  if (word === 'Growing') return 'text-rising'
  if (word === 'Slowing' || word === 'Slowing lately') return 'text-warning'
  if (word === 'Too early' || word === 'No new video' || word === 'Mostly one video' || word === 'No YouTube') return 'text-muted-foreground'
}
