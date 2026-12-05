import { useCallback } from 'react'
import { Plus, RotateCw, ShieldCheck, TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type Channel } from '@/lib/api'
import { useRequest } from '@/lib/use-request'

export function OverviewPage() {
  const load = useCallback((signal: AbortSignal) => api.channels(signal), [])
  const { state, reload } = useRequest(load)

  if (state.status === 'loading') return <BillSkeleton />
  if (state.status === 'error') return <ApiError onRetry={reload} />
  if (state.data.length === 0) return <EmptyBill />
  return <Bill channels={state.data} />
}

/** Channels set like a festival lineup. Billing by momentum arrives with video stats. */
function Bill({ channels }: { channels: Channel[] }) {
  return (
    <section aria-labelledby="bill-title" className="flex flex-col gap-6">
      <h2 id="bill-title" className="sr-only">
        Your channels
      </h2>
      <ul className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
        {channels.map((channel) => (
          <li key={channel.id} className="font-heading text-5xl leading-none font-extrabold uppercase">
            {channel.name}
          </li>
        ))}
      </ul>
      <p className="max-w-prose text-muted-foreground">
        Channels move up the bill by how fast their videos grow, once video stats are collected.
      </p>
      <div>
        <Button asChild variant="outline">
          <a href="#/settings">
            <Plus />
            Add a channel
          </a>
        </Button>
      </div>
    </section>
  )
}

function EmptyBill() {
  return (
    <section
      aria-labelledby="empty-bill-title"
      className="mx-auto flex w-full max-w-5xl flex-col rounded-sm border-2 border-foreground"
    >
      <div className="flex flex-col gap-4 p-6 sm:p-10">
        <h2
          id="empty-bill-title"
          className="font-heading text-5xl leading-[0.9] font-extrabold text-balance uppercase sm:text-6xl lg:text-7xl"
        >
          Nothing on the bill yet
        </h2>
        <p className="max-w-[60ch] text-pretty text-muted-foreground">
          A channel groups the YouTube, TikTok and Instagram accounts you publish under, plus its
          contact email. Add one, and its videos take their place on this bill, the fastest growing
          on top.
        </p>
      </div>

      {/* The empty lineup: the billing steps down by tier, like a festival poster. */}
      <ol aria-hidden="true" className="px-6 sm:px-10">
        <TierLine label="Headliner" slots={1} className="text-5xl sm:text-6xl" />
        <TierLine label="Main stage" slots={2} className="text-3xl sm:text-4xl" />
        <TierLine label="Also playing" slots={3} className="text-xl sm:text-2xl" />
      </ol>

      <div className="mt-6 flex flex-col gap-4 border-t-2 border-foreground p-6 sm:flex-row sm:items-center sm:justify-between sm:px-10">
        <Button asChild size="lg">
          <a href="#/settings">
            <Plus />
            Add a channel
          </a>
        </Button>
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
          Read-only: ViewFlare never posts or replies for you.
        </p>
      </div>
    </section>
  )
}

function TierLine({ label, slots, className }: { label: string; slots: number; className: string }) {
  return (
    <li className="flex items-baseline justify-between gap-4 border-t border-border py-3">
      <span className={`font-heading leading-none font-extrabold text-muted-foreground/45 uppercase ${className}`}>
        {Array.from({ length: slots }, () => 'TBA').join(' · ')}
      </span>
      <span className="shrink-0 text-sm text-muted-foreground">{label}</span>
    </li>
  )
}

function BillSkeleton() {
  return (
    <div role="status" aria-label="Loading channels" className="mx-auto flex w-full max-w-5xl flex-col gap-3">
      <Skeleton className="h-20 w-full" />
      <div className="grid grid-cols-2 gap-3">
        <Skeleton className="h-11" />
        <Skeleton className="h-11" />
      </div>
      <div className="grid grid-cols-3 gap-3">
        <Skeleton className="h-8" />
        <Skeleton className="h-8" />
        <Skeleton className="h-8" />
      </div>
    </div>
  )
}

export function ApiError({ onRetry }: { onRetry: () => void }) {
  return (
    <section
      role="alert"
      className="mx-auto flex w-full max-w-5xl flex-col gap-4 rounded-lg border border-destructive/40 bg-destructive/5 p-6 sm:flex-row sm:items-start"
    >
      <TriangleAlert className="size-5 shrink-0 text-destructive" aria-hidden="true" />
      <div className="flex flex-1 flex-col gap-1">
        <h2 className="font-semibold">Can't reach the ViewFlare API</h2>
        <p className="text-sm text-muted-foreground">
          Start it with <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">python -m viewflare</code>,
          then try again.
        </p>
      </div>
      <Button variant="outline" onClick={onRetry}>
        <RotateCw />
        Try again
      </Button>
    </section>
  )
}
