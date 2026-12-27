import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ChevronLeft, ChevronRight, Clock, TriangleAlert, Users } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogHeader } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { VideosViews } from '@/components/videos-views'
import { api, type Calendar, type FilterChannel, type Release } from '@/lib/api'
import { addMonths, dayKey, monthOf, monthParam, rangeOf, todayKey, weeksOf } from '@/lib/calendar'
import { appHref, useHash, type Filter } from '@/lib/filter'
import { duration, PLATFORM_LABELS } from '@/lib/format'
import { CALENDAR } from '@/lib/routes'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'
import { ApiError } from '@/pages/overview'

const RELOAD_MS = 60_000
const SHORT: Record<Release['network'], string> = { youtube: 'YT', instagram: 'IG', tiktok: 'TT' }

const times = new Intl.DateTimeFormat('en', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const monthNames = new Intl.DateTimeFormat('en', { month: 'long', year: 'numeric' })
const weekdays = new Intl.DateTimeFormat('en', { weekday: 'short' })
const dayNames = new Intl.DateTimeFormat('en', { weekday: 'long', day: 'numeric', month: 'long' })
const moments = new Intl.DateTimeFormat('en', {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
const names = new Intl.ListFormat('en')
const compactViews = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 })

/** The calendar view of Videos: one month of releases, published and scheduled. Read-only. */
export function CalendarPage({ filter }: { filter: Filter }) {
  const hash = useHash()
  const asked = new URLSearchParams(hash.split('?')[1]).get('month')
  const month = monthOf(asked)
  const key = `${monthParam(month)}-${filter.channel ?? ''}-${filter.network ?? ''}`
  return (
    <div className="flex w-full flex-col gap-4">
      <VideosViews current="calendar" />
      <MonthBar month={month} />
      {/* A new month or filter starts from the skeleton, never from the last one's releases. */}
      <Month key={key} month={monthParam(month)} channel={filter.channel} network={filter.network} />
    </div>
  )
}

function MonthBar({ month }: { month: Date }) {
  const link = (to: Date) => appHref(`${CALENDAR}?month=${monthParam(to)}`)
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 aria-live="polite" className="font-heading text-3xl leading-none font-extrabold uppercase">
        {monthNames.format(month)}
      </h2>
      <nav aria-label="Month" className="flex items-center gap-2">
        <Button asChild variant="outline" size="icon">
          <a href={link(addMonths(month, -1))} aria-label="Previous month">
            <ChevronLeft aria-hidden="true" />
          </a>
        </Button>
        <Button asChild variant="outline">
          <a href={appHref(CALENDAR)}>Today</a>
        </Button>
        <Button asChild variant="outline" size="icon">
          <a href={link(addMonths(month, 1))} aria-label="Next month">
            <ChevronRight aria-hidden="true" />
          </a>
        </Button>
      </nav>
    </div>
  )
}

function Month({ month: asked, channel, network }: { month: string; channel?: number; network?: Release['network'] }) {
  const month = useMemo(() => monthOf(asked), [asked])
  const weeks = useMemo(() => weeksOf(month), [month])
  const load = useCallback(
    (signal: AbortSignal) => api.calendar({ ...rangeOf(weeks), channel_id: channel, network }, signal),
    [weeks, channel, network],
  )
  const { state, reload, refresh } = useRequest(load, RELOAD_MS)
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  // The pictures are the filter's: a channel has one everywhere.
  const loadChannels = useCallback((signal: AbortSignal) => api.filterChannels(signal), [])
  const { state: channels } = useRequest(loadChannels)
  const [open, setOpen] = useState<Release | null>(null)

  if (state.status === 'loading') {
    return (
      <div role="status" aria-label="Loading the calendar">
        <Skeleton className="h-96 w-full" />
      </div>
    )
  }
  if (state.status === 'error') return <ApiError onRetry={reload} />

  const data = state.data
  const pictures = new Map((channels.status === 'success' ? channels.data : []).map((item) => [item.id, item]))
  const days = new Map<string, Release[]>()
  for (const release of data.releases) {
    const found = dayKey(new Date(release.at))
    days.set(found, [...(days.get(found) ?? []), release])
  }
  const inMonth = weeks.flat().filter((date) => date.getMonth() === month.getMonth())
  const listed = inMonth.filter((date) => days.has(dayKey(date)))
  const shared = { days, pictures, onOpen: setOpen }

  return (
    <>
      <Notes data={data} empty={listed.length === 0} />
      <div className="@container">
        <MonthGrid weeks={weeks} month={month} {...shared} />
        <DayList dates={listed} {...shared} />
      </div>
      <Legend />
      <Dialog open={open !== null} onOpenChange={(value) => !value && setOpen(null)}>
        {open && <ScheduledDetails release={open} />}
      </Dialog>
    </>
  )
}

/** What the calendar is missing, in one short line each. */
function Notes({ data, empty }: { data: Calendar; empty: boolean }) {
  const others = data.networks.filter((item) => item !== 'youtube').map((item) => PLATFORM_LABELS[item])
  if (!empty && data.failed.length === 0 && data.not_connected.length === 0 && others.length === 0) return null
  return (
    <div className="flex flex-col gap-1 text-sm text-muted-foreground">
      {data.failed.length > 0 && (
        <p role="alert" className="flex items-center gap-2 text-destructive">
          <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
          Last refresh failed: {names.format(data.failed)}.
        </p>
      )}
      {data.not_connected.length > 0 && (
        <p>
          Connect Google to see scheduled videos: {names.format(data.not_connected)}.{' '}
          <a href={appHref('#/settings?section=connections')} className="underline underline-offset-4 hover:text-foreground">
            Open Settings
          </a>
        </p>
      )}
      {others.length > 0 && <p>{names.format(others)}: published posts only.</p>}
      {empty && <p className="text-foreground">Nothing this month.</p>}
    </div>
  )
}

type Shared = {
  days: Map<string, Release[]>
  pictures: Map<number, FilterChannel>
  onOpen: (release: Release) => void
}

/** The networks on which a day has releases close together. */
function closeNetworks(releases: Release[]) {
  return [...new Set(releases.filter((item) => item.close_to.length > 0).map((item) => PLATFORM_LABELS[item.network]))]
}

function Close({ releases, className }: { releases: Release[]; className?: string }) {
  const networks = closeNetworks(releases)
  if (networks.length === 0) return null
  return (
    <span className={cn('flex items-center gap-1 text-xs font-semibold', className)}>
      <Users className="size-3.5 shrink-0" aria-hidden="true" />
      Close: {names.format(networks)}
    </span>
  )
}

/** A month at a glance, where there is room for seven columns. */
function MonthGrid({ weeks, month, days, pictures, onOpen }: Shared & { weeks: Date[][]; month: Date }) {
  const today = todayKey()
  return (
    <table className="hidden w-full table-fixed border-separate border-spacing-0 overflow-hidden frame @min-[52rem]:table">
      <caption className="sr-only">Releases of {monthNames.format(month)}</caption>
      <thead>
        <tr>
          {weeks[0].map((date) => (
            <th key={date.getDay()} scope="col" className="border-b border-border px-2 py-1.5 text-left text-sm font-medium text-muted-foreground">
              {weekdays.format(date)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {weeks.map((week) => (
          <tr key={dayKey(week[0])}>
            {week.map((date) => {
              const releases = days.get(dayKey(date)) ?? []
              const outside = date.getMonth() !== month.getMonth()
              const current = dayKey(date) === today
              return (
                <td
                  key={dayKey(date)}
                  aria-current={current ? 'date' : undefined}
                  className={cn('h-28 border-b border-l border-border p-1.5 align-top first:border-l-0 [tr:last-child>&]:border-b-0', outside && 'bg-muted/50')}
                >
                  <div className="flex flex-col gap-1">
                    <span
                      aria-hidden="true"
                      className={cn(
                        'w-fit min-w-6 rounded-full px-1.5 text-center text-sm tabular-nums',
                        current ? 'bg-foreground font-semibold text-background' : outside && 'text-muted-foreground',
                      )}
                    >
                      {date.getDate()}
                    </span>
                    <span className="sr-only">
                      {dayNames.format(date)}
                      {current && ', today'}
                    </span>
                    <Close releases={releases} />
                    {releases.length > 0 && (
                      <ul className="flex flex-col gap-1">
                        {releases.map((release, index) => (
                          <li key={index}>
                            <Entry release={release} picture={pictures.get(release.channel_id)} onOpen={onOpen} />
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </td>
              )
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** The same month day by day, for a narrow screen: only the days with a release. */
function DayList({ dates, days, pictures, onOpen }: Shared & { dates: Date[] }) {
  const today = todayKey()
  if (dates.length === 0) return null
  return (
    <ol className="flex flex-col gap-4 @min-[52rem]:hidden">
      {dates.map((date) => {
        const releases = days.get(dayKey(date))!
        const current = dayKey(date) === today
        return (
          <li key={dayKey(date)} aria-current={current ? 'date' : undefined} className="flex flex-col gap-2">
            <h3 className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-1 text-sm font-semibold">
              <span>
                {dayNames.format(date)}
                {current && ' · Today'}
              </span>
              <Close releases={releases} />
            </h3>
            <ul className="flex flex-col gap-2">
              {releases.map((release, index) => (
                <li key={index}>
                  <Entry release={release} picture={pictures.get(release.channel_id)} onOpen={onOpen} wide />
                </li>
              ))}
            </ul>
          </li>
        )
      })}
    </ol>
  )
}

/**
 * One release: time, network, channel and title. A scheduled one has a dashed orange edge and
 * a clock, and opens its details; a published one has a solid green edge and its views, and
 * opens its page.
 */
function Entry({
  release,
  picture,
  onOpen,
  wide = false,
}: {
  release: Release
  picture?: FilterChannel
  onOpen: (release: Release) => void
  wide?: boolean
}) {
  const close = release.close_to.length > 0 ? `Within 3 h of ${names.format(release.close_to)}` : undefined
  const style = cn(
    'flex w-full min-w-0 flex-col gap-0.5 rounded-md border px-1.5 py-1 text-left text-xs hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring',
    release.scheduled ? 'border-dashed border-scheduled' : 'border-published bg-card',
    wide && 'px-3 py-2 text-sm',
  )
  const body: ReactNode = (
    <>
      <span className="flex min-w-0 items-center gap-1 tabular-nums">
        {release.scheduled && <Clock className="size-3 shrink-0" aria-hidden="true" />}
        <span className="font-semibold">{times.format(new Date(release.at))}</span>
        <span className="text-muted-foreground">
          <span aria-hidden="true">{wide ? PLATFORM_LABELS[release.network] : SHORT[release.network]}</span>
          <span className="sr-only">{PLATFORM_LABELS[release.network]},</span>
        </span>
        {release.scheduled && <span className={cn('ml-auto font-semibold', !wide && 'sr-only')}>Scheduled</span>}
        {!release.scheduled && <span className="sr-only">Published,</span>}
      </span>
      <span className="flex min-w-0 items-center gap-1">
        <ChannelAvatar name={release.channel_name} url={picture?.avatar_url ?? null} className="size-3.5" />
        <span className="truncate text-muted-foreground">{release.channel_name}</span>
      </span>
      <span className={cn('font-medium break-words', 'line-clamp-2')}>{release.title}</span>
      {release.views !== null && (
        <span className="text-muted-foreground tabular-nums">
          {compactViews.format(release.views)} {release.views === 1 ? 'view' : 'views'}
        </span>
      )}
      {close && <span className={cn(wide ? 'text-xs text-muted-foreground' : 'sr-only')}>{close}</span>}
    </>
  )
  const hint = [release.title, close].filter(Boolean).join(' · ')
  return release.scheduled ? (
    <button type="button" title={hint} onClick={() => onOpen(release)} className={style}>
      {body}
    </button>
  ) : (
    <a href={appHref(`#/videos/${release.id}`)} title={hint} className={style}>
      {body}
    </a>
  )
}

function Legend() {
  return (
    <ul className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted-foreground">
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="h-3.5 w-5 rounded-sm border border-published bg-card" />
        Published
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="grid h-3.5 w-5 place-items-center rounded-sm border border-dashed border-scheduled">
          <Clock className="size-2.5" />
        </span>
        Scheduled
      </li>
      <li className="flex items-center gap-1.5">
        <Users className="size-3.5" aria-hidden="true" />
        Close: two channels within 3 h on one network
      </li>
    </ul>
  )
}

function ScheduledDetails({ release }: { release: Release }) {
  const [broken, setBroken] = useState(false)
  return (
    <DialogContent>
      <DialogHeader title={release.title} />
      <DialogBody>
        {release.thumbnail_url && !broken && (
          <img src={release.thumbnail_url} alt="" onError={() => setBroken(true)} className="aspect-video w-full rounded-sm bg-muted object-cover" />
        )}
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="text-muted-foreground">Scheduled</dt>
          <dd className="font-semibold tabular-nums">{moments.format(new Date(release.at))}</dd>
          <dt className="text-muted-foreground">Channel</dt>
          <dd>{release.channel_name}</dd>
          <dt className="text-muted-foreground">Network</dt>
          <dd>{PLATFORM_LABELS[release.network]}</dd>
          {release.duration_seconds !== null && (
            <>
              <dt className="text-muted-foreground">Length</dt>
              <dd className="tabular-nums">{duration(release.duration_seconds)}</dd>
            </>
          )}
          {release.close_to.length > 0 && (
            <>
              <dt className="text-muted-foreground">Within 3 h of</dt>
              <dd>{names.format(release.close_to)}</dd>
            </>
          )}
        </dl>
      </DialogBody>
    </DialogContent>
  )
}
