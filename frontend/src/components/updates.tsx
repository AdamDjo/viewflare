import { useCallback, type ReactNode } from 'react'
import { TriangleAlert } from 'lucide-react'

import { ErasureList } from '@/components/erasures'
import { Button } from '@/components/ui/button'
import { api, type UpdateRun, type Updates as UpdatesStatus } from '@/lib/api'
import { numbers, since, when } from '@/lib/format'
import { useIsGuest } from '@/lib/session'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

const REFRESH_MS = 30_000

const moment = (iso: string) =>
  new Date(iso).toLocaleString('en', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

const WAITING = {
  guest: ['removed person', 'removed people'],
  sign_in: ['sign-in', 'sign-ins'],
  figures: ['person who withdrew YouTube access', 'people who withdrew YouTube access'],
} as const

/** Settings > Automatic updates, for the owner of the server. */
export function Updates() {
  return useIsGuest() ? null : <Status />
}

function Status() {
  const load = useCallback((signal: AbortSignal) => api.updates(signal), [])
  const { state, reload } = useRequest(load, REFRESH_MS)
  return (
    <section aria-labelledby="updates-heading" className="flex flex-col gap-2">
      <h2 id="updates-heading" className="font-heading text-2xl leading-none font-extrabold uppercase">
        Automatic updates
      </h2>
      {state.status === 'error' && (
        <p role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          Can't load the automatic updates.
          <Button variant="outline" size="sm" onClick={reload}>
            Try again
          </Button>
        </p>
      )}
      {state.status === 'success' && <Details updates={state.data} />}
    </section>
  )
}

function Details({ updates }: { updates: UpdatesStatus }) {
  const { alive, seen_at, auto_refresh, run, next_run_at, problems, pending_erasures, erasures, usage } = updates
  return (
    <>
      {!alive && (
        <p role="alert" className="flex items-center gap-2 text-sm font-semibold text-destructive">
          <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
          Automatic updates are not running.
        </p>
      )}
      <dl className="frame flex flex-col divide-y divide-border px-4">
        <Line name="Status">
          {alive ? (
            <span className="flex items-center gap-2">
              <span aria-hidden="true" className="size-2 rounded-full bg-published" />
              {auto_refresh ? 'Running' : 'Off in .env, erasures still run'}
            </span>
          ) : seen_at ? (
            `Last seen ${since(seen_at)}`
          ) : (
            'Never started'
          )}
        </Line>
        <Line name="Last run">{run ? <Run run={run} /> : 'None yet'}</Line>
        {alive && auto_refresh && next_run_at && <Line name="Next run">{moment(next_run_at)}</Line>}
        {pending_erasures.map((item) => (
          <Line key={item.kind} name="To erase">
            {item.count} {WAITING[item.kind][item.count === 1 ? 0 : 1]}, by {moment(item.by)} at the latest
          </Line>
        ))}
      </dl>
      {usage && <Usage usage={usage} />}
      {problems.length > 0 && (
        <ul aria-label="Updates that failed" className="frame flex flex-col divide-y divide-border px-4">
          {problems.map((problem) => (
            <li key={problem.who} className="flex min-h-12 flex-col justify-center py-2">
              <span className="truncate font-medium">{problem.who}</span>
              <span className="text-sm text-destructive">{problem.problem}</span>
            </li>
          ))}
        </ul>
      )}
      {erasures.length > 0 && <ErasureList erasures={erasures} label="Erased" />}
    </>
  )
}

/** Today's YouTube units, the server's and each person's. */
function Usage({ usage }: { usage: NonNullable<UpdatesStatus['usage']> }) {
  return (
    <>
      <ul aria-label="YouTube units used today" className="frame flex flex-col divide-y divide-border px-4 text-sm">
        <li className="flex min-h-12 flex-wrap items-center justify-between gap-x-4 py-2 font-semibold">
          <span>YouTube today</span>
          <span className="tabular-nums">
            {numbers.format(usage.used)} of {numbers.format(usage.budget)} units
          </span>
        </li>
        {usage.people.map((person, index) => (
          <li key={index} className="flex min-h-12 items-center justify-between gap-4 py-2">
            <span className="truncate">{person.who}</span>
            <span
              className={cn('shrink-0 tabular-nums', person.limit !== null && person.used >= person.limit && 'font-semibold')}
            >
              {numbers.format(person.used)}
              {person.limit === null ? ', no limit' : ` of ${numbers.format(person.limit)}`}
              {person.limit !== null && person.used >= person.limit && ', reached'}
            </span>
          </li>
        ))}
      </ul>
      <p className="text-sm text-muted-foreground">
        New day {when(usage.resets_at)}. A channel two people follow is read once but counted for each.
      </p>
    </>
  )
}

function Run({ run }: { run: UpdateRun }) {
  const people = (count: number) => `${count} ${count === 1 ? 'person' : 'people'}`
  const outcome = {
    ok: `${people(run.updated)} updated`,
    failed: `${run.failed} of ${people(run.updated)} failed`,
    interrupted: 'Interrupted',
    running: 'Running now',
  }[run.result]
  return (
    <span className={cn('tabular-nums', run.result === 'failed' && 'text-destructive')}>
      {moment(run.started_at)} · {outcome}
      {run.seconds !== null && ` · ${run.seconds < 60 ? `${run.seconds} s` : `${Math.round(run.seconds / 60)} min`}`}
    </span>
  )
}

function Line({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex min-h-12 flex-wrap items-center gap-x-4 py-2 text-sm">
      <dt className="w-24 shrink-0 text-muted-foreground">{name}</dt>
      <dd className="min-w-0 font-medium">{children}</dd>
    </div>
  )
}
