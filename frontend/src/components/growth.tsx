import { useCallback, useEffect, type ReactNode } from 'react'

import { AdviceBody } from '@/components/advice'
import { ChannelAvatar } from '@/components/channel-avatar'
import { Change } from '@/components/channel-figures'
import { TrafficSources } from '@/components/traffic-sources'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type ChannelSummary, type Funnel, type GrowthCell, type GrowthChannel, type GrowthFormat, type GrowthSources, type GrowthStep } from '@/lib/api'
import { appHref, type Period } from '@/lib/filter'
import { day, gains, numbers, percents, rate } from '@/lib/format'
import { onSetupSignal } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000

const FORMATS: Record<GrowthFormat, string> = { long: 'Long videos', shorts: 'Shorts' }

const STEPS: { step: GrowthStep; label: string; hint: string; none: string; show: (value: number) => string }[] = [
  { step: 'shown', label: 'Shown', hint: 'thumbnail impressions', none: 'Not yet', show: (value) => numbers.format(value) },
  { step: 'clicked', label: 'Clicked', hint: 'click rate', none: 'Too few to rate', show: rate },
  { step: 'views', label: 'Viewed', hint: 'views', none: 'Not yet', show: (value) => numbers.format(value) },
  { step: 'watched', label: 'Watched', hint: 'average share of the video', none: 'No views', show: (value) => percents.format(value / 100) },
]

function useGrowth(id: number | undefined, period: Period) {
  const load = useCallback(
    async (signal: AbortSignal) => ({ period, channels: (await api.growth(id, period, signal)).channels }),
    [id, period],
  )
  const request = useRequest(load, RELOAD_MS)
  const { refresh } = request
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  return request
}

/** The Growth tab of a channel page: where it loses people, what to do, and where its views come from. */
export function ChannelGrowth({ id, period }: { id: number; period: Period }) {
  const { state, reload } = useGrowth(id, period)
  if (state.status === 'error') return <LoadError onRetry={reload} />
  if (state.status === 'loading' || state.data.period !== period) return <Skeleton className="h-64 w-full" />
  const [channel] = state.data.channels
  if (!channel) return null
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card offset="sm" className="min-w-0 self-start p-4 sm:p-5">
          <section aria-labelledby="funnel-title" className="flex flex-col gap-3">
            <h2 id="funnel-title" className="text-sm text-muted-foreground">
              {channel.off ? `Last ${period} days` : `Last ${period} days against your usual; rates against the ${period} days before`}
            </h2>
            <FunnelBody channel={channel} />
            {channel.funnel && <HowToRead funnel={channel.funnel} />}
          </section>
        </Card>
        {channel.funnel && !channel.off && <NextSteps channel={channel} />}
      </div>
      {channel.sources && <Sources sources={channel.sources} period={period} />}
    </div>
  )
}

/** The Growth tab of Overview: every channel at each step, each against its own past. */
export function OverviewGrowth({ period, channels }: { period: Period; channels: ChannelSummary[] }) {
  const { state, reload } = useGrowth(undefined, period)
  if (state.status === 'error') return <LoadError onRetry={reload} />
  if (state.status === 'loading' || state.data.period !== period) return <Skeleton className="h-64 w-full" />
  // The order of the channel list: what needs attention first, never by size.
  const rank = (channel: GrowthChannel) => channels.findIndex((item) => item.id === channel.id)
  const found = [...state.data.channels].sort((a, b) => rank(a) - rank(b))
  const shown = found.filter((channel) => channel.funnel)
  return (
    <div className="flex flex-col gap-6">
      <p className="text-sm text-muted-foreground">
        Each channel against its own usual; rates against the {period} days before.
      </p>
      {shown.length > 0 && (
        <ul className="grid items-start gap-6 lg:grid-cols-2 [&>li:only-child]:col-span-full">
          {shown.map((channel) => (
            <li key={channel.id} className="min-w-0">
              <Card offset="sm" className="flex flex-col gap-3 p-4 sm:p-5">
                <Name channel={channel} />
                <FunnelBody channel={channel} />
              </Card>
            </li>
          ))}
        </ul>
      )}
      <ul className="flex flex-col gap-2">
        {found
          .filter((channel) => !channel.funnel)
          .map((channel) => (
            <li key={channel.id} className="flex flex-wrap items-start gap-x-3 gap-y-1">
              <Name channel={channel} />
              <p className="text-sm text-muted-foreground">
                <StateNote channel={channel} />
              </p>
            </li>
          ))}
      </ul>
      {shown.length > 0 && <HowToRead funnel={{ formats: shown.flatMap((channel) => channel.funnel!.formats) }} />}
    </div>
  )
}

function Name({ channel }: { channel: GrowthChannel }) {
  return (
    <h2 className="flex shrink-0 items-center gap-2 font-semibold">
      <ChannelAvatar name={channel.name} url={channel.avatar_url} />
      <a href={appHref(`#/channels/${channel.id}?tab=growth`)} className="rounded-sm underline-offset-4 hover:underline">
        {channel.name}
      </a>
    </h2>
  )
}

const settingsLink = (label: string, section = '') => (
  <a className="font-semibold text-foreground underline underline-offset-4" href={appHref(`#/settings${section}`)}>
    {label}
  </a>
)

function StateNote({ channel }: { channel: GrowthChannel }): ReactNode {
  if (channel.state === 'no_youtube') return <>Link a YouTube account in {settingsLink('Settings')} to see its steps.</>
  if (channel.state === 'off') return <>Studio metrics are off for this channel in {settingsLink('Settings')}.</>
  if (channel.state === 'connect') return <>{settingsLink('Connect Google', '?section=connections')} to see its steps.</>
  return 'Google has not sent figures yet. They arrive 1 to 2 days after connecting.'
}

/** The sentence about the weakest step, then each step per format with its change. */
function FunnelBody({ channel }: { channel: GrowthChannel }) {
  const { funnel } = channel
  if (!funnel) {
    return (
      <p className="text-muted-foreground">
        <StateNote channel={channel} />
      </p>
    )
  }
  const { formats, steps, subscribers, weakest } = funnel
  const rows = STEPS.filter(({ step }) => formats.some((format) => steps[step][format].value !== null))
  return (
    <>
      {funnel.summary && <p className="text-lg font-semibold text-balance">{funnel.summary}</p>}
      {channel.reconnect && (
        <p className="text-sm">
          Google no longer accepts this connection, so these figures have stopped.{' '}
          {settingsLink('Connect again', '?section=connections')}
        </p>
      )}
      {formats.length === 0 ? (
        <p className="text-muted-foreground">No views or impressions in these days.</p>
      ) : (
        <table className="w-full table-fixed text-sm tabular-nums">
          <thead>
            <tr className="border-b-2 border-foreground">
              <th scope="col" className="w-[34%] py-2 pr-2 text-left font-medium text-muted-foreground">
                Step
              </th>
              {formats.map((format) => (
                <th key={format} scope="col" className="py-2 pl-2 text-left font-semibold">
                  {FORMATS[format]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ step, label, hint, none, show }) => (
              <tr key={step} className="border-b align-top last:border-b-0">
                <StepName label={label} hint={hint} />
                {formats.map((format) => (
                  <td key={format} className="py-2.5 pl-2">
                    <Figure cell={steps[step][format]} none={step === 'clicked' && steps.shown[format].value === null ? 'Not yet' : none} show={show} weakest={weakest?.step === step && weakest.format === format}>
                      {steps[step][format].share != null && `${percents.format(steps[step][format].share!)} of all views`}
                    </Figure>
                  </td>
                ))}
              </tr>
            ))}
            {subscribers.value !== null && (
              <tr className="align-top">
                <StepName label="Subscribed" hint="net subscribers, all formats" />
                <td colSpan={formats.length} className="py-2.5 pl-2">
                  <Figure cell={subscribers} show={(value) => gains.format(value)} weakest={weakest?.step === 'subscribers'} />
                </td>
              </tr>
            )}
          </tbody>
        </table>
      )}
      <ul className="flex flex-col gap-1 text-sm text-muted-foreground">
        {funnel.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </>
  )
}

function StepName({ label, hint }: { label: string; hint: string }) {
  return (
    <th scope="row" className="py-2.5 pr-2 text-left font-semibold">
      {label}
      <span className="block font-normal text-muted-foreground">{hint}</span>
    </th>
  )
}

function Figure({ cell, show, weakest, none = 'Not yet', children }: { none?: string; cell: GrowthCell; show: (value: number) => string; weakest: boolean; children?: ReactNode }) {
  if (cell.value === null) return <span className="text-muted-foreground">{none}</span>
  return (
    <span className="flex flex-col items-start gap-0.5">
      <span className="flex flex-wrap items-baseline gap-x-2">
        <span className="text-xl font-semibold">{show(cell.value)}</span>
        {cell.change !== null && <Change value={cell.change} />}
      </span>
      {cell.previous !== null && (
        <span className="text-muted-foreground">
          {cell.usual ? 'usually' : 'was'} {show(cell.previous)}
        </span>
      )}
      {children && <span className="text-muted-foreground">{children}</span>}
      {weakest && <span className="mt-1 rounded-full bg-foreground px-2 py-0.5 font-semibold whitespace-nowrap text-background">Weakest</span>}
    </span>
  )
}

/** What keeps the steps from being read as a subtraction. */
function HowToRead({ funnel }: { funnel: Pick<Funnel, 'formats'> }) {
  return (
    <p className="max-w-[75ch] text-sm text-muted-foreground">
      YouTube figures. "Usually" is the median week. Steps don't subtract from each other.
      {funnel.formats.includes('shorts') && ' Shorts click rate: outside the feed only.'}
    </p>
  )
}

const compares = ({ steps, subscribers }: Funnel) =>
  subscribers.previous !== null || Object.values(steps).some((step) => step.long.previous !== null || step.shorts.previous !== null)

/** What to do about the channel as a whole; Advice speaks about single videos. */
function NextSteps({ channel }: { channel: GrowthChannel }) {
  return (
    <section aria-labelledby="steps-title" className="flex min-w-0 flex-col gap-3">
      <h2 id="steps-title" className="text-lg font-semibold">
        Next steps
      </h2>
      {channel.actions.length === 0 ? (
        <p className="text-muted-foreground">
          {compares(channel.funnel!)
            ? 'None: a next step only follows from a step that moved by 15% or more and that a video can show.'
            : 'None yet: a next step comes once a step can be compared.'}
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {channel.actions.map((action) => (
            <li key={action.videoId}>
              <Card className="flex p-4">
                <AdviceBody advice={action} />
              </Card>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Sources({ sources, period }: { sources: GrowthSources; period: number }) {
  if (!sources.enabled) {
    return <p className="text-muted-foreground">Traffic sources are off for this channel in {settingsLink('Settings')}.</p>
  }
  const rated = (format: GrowthFormat) => !!sources.reach?.[format].sources.length
  const formats = (['long', 'shorts'] as const).filter((format) => sources[format].length > 0 || rated(format))
  return (
    <section aria-labelledby="sources-title" className="flex flex-col gap-3">
      <h2 id="sources-title" className="text-lg font-semibold">
        Where YouTube views come from
      </h2>
      <p className="max-w-[75ch] text-sm text-muted-foreground">
        Views count each video's whole life, not the last {period} days.
        {sources.reach_through && ` Impressions and click rate cover the last ${period} days, up to ${day(sources.reach_through)}.`}
        {sources.reach_note && ` ${sources.reach_note}`}
      </p>
      {formats.length === 0 ? (
        <p className="text-muted-foreground">No traffic sources from Google yet.</p>
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-2 [&>*:only-child]:col-span-full">
          {formats.map((format) => (
            <Card key={format} offset="sm" className="flex min-w-0 flex-col gap-2 p-4 sm:p-5">
              <h3 className="font-semibold">{FORMATS[format]}</h3>
              <TrafficSources views={sources[format]} reach={sources.reach} short={format === 'shorts'} />
            </Card>
          ))}
        </div>
      )}
    </section>
  )
}

function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3">
      <p>Growth figures could not be loaded.</p>
      <Button size="sm" variant="outline" onClick={onRetry}>
        Try again
      </Button>
    </div>
  )
}
