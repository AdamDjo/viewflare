/** Months and days of the release calendar, in the user's own time zone. */

/** `2026-12`, as written in the address; anything else is the current month. */
export function monthOf(value: string | null, today = new Date()): Date {
  const found = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(value ?? '')
  return found ? new Date(Number(found[1]), Number(found[2]) - 1, 1) : new Date(today.getFullYear(), today.getMonth(), 1)
}

export const addMonths = (month: Date, by: number) => new Date(month.getFullYear(), month.getMonth() + by, 1)

export const monthParam = (month: Date) => `${month.getFullYear()}-${String(month.getMonth() + 1).padStart(2, '0')}`

export const dayKey = (date: Date) => `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`

export const todayKey = () => dayKey(new Date())

/**
 * The whole weeks, Monday first, that show a month. Days are made from their date, never by
 * adding 24 hours, so a change of clock moves none of them.
 */
export function weeksOf(month: Date): Date[][] {
  const year = month.getFullYear()
  const index = month.getMonth()
  const lead = (new Date(year, index, 1).getDay() + 6) % 7
  const days = new Date(year, index + 1, 0).getDate()
  return Array.from({ length: Math.ceil((lead + days) / 7) }, (_, week) =>
    Array.from({ length: 7 }, (_, day) => new Date(year, index, 1 - lead + week * 7 + day)),
  )
}

/** The moment the first day shown begins, and the one after the last. */
export function rangeOf(weeks: Date[][]): { start: string; end: string } {
  const first = weeks[0][0]
  const last = weeks[weeks.length - 1][6]
  const after = new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1)
  return { start: first.toISOString(), end: after.toISOString() }
}
