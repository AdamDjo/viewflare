import type { Erasure } from '@/lib/api'

const day = (moment: string) => new Date(moment).toLocaleDateString('en', { day: 'numeric', month: 'short' })

const ERASED: Record<Erasure['kind'], Partial<Record<Erasure['outcome'], string>>> = {
  account: { erased: 'An account was erased' },
  guest: { erased: "A removed person's data was erased" },
  figures: { erased: 'Private figures of a withdrawn YouTube access were erased' },
  sign_in: {
    revoked: 'A network revoked a sign-in on a new try',
    gave_up: 'A sign-in was erased here without the network answering',
  },
}

/** For the owner: what was erased, never whose. */
export function ErasureList({ erasures, label }: { erasures: Erasure[]; label: string }) {
  return (
    <ul aria-label={label} className="frame flex flex-col divide-y divide-border px-4">
      {erasures.map((erasure, index) => (
        <li key={index} className="flex min-h-12 items-center gap-4 py-2 text-sm">
          <span className="w-14 shrink-0 text-muted-foreground tabular-nums">{day(erasure.happened_at)}</span>
          {ERASED[erasure.kind][erasure.outcome]}
        </li>
      ))}
    </ul>
  )
}
