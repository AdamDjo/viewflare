export const numbers = new Intl.NumberFormat('en')
export const gains = new Intl.NumberFormat('en', { signDisplay: 'exceptZero' })
export const scores = new Intl.NumberFormat('en', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
export const dates = new Intl.DateTimeFormat('en', { day: 'numeric', month: 'short', year: 'numeric' })
// Same threshold as the API: a score compares with at least this many videos.
export const SCORE_MIN_PEERS = 3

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
