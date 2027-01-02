import { useCallback, useEffect, useState, type ReactNode } from 'react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { RpmDialog } from '@/components/rpm-dialog'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type ChannelSummary, type MoneyChannel, type MoneyLine, type PartnerGoal, type PartnerTier } from '@/lib/api'
import { appHref, type Period } from '@/lib/filter'
import { day, numbers } from '@/lib/format'
import { onSetupSignal } from '@/lib/setup-events'
import type { Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000

const FORMATS: Record<string, string> = { video: 'Long videos', short: 'Shorts', live: 'Live', all: 'All formats' }
const months = new Intl.DateTimeFormat('en', { month: 'short', year: 'numeric', timeZone: 'UTC' })
const month = (iso: string) => months.format(new Date(`${iso}T00:00:00Z`))

function amount(value: number, currency: string) {
  // Cents matter for small channels, not past a thousand.
  const size = Math.abs(value)
  const digits = size >= 1000 ? 0 : size > 0 && size < 0.1 ? 3 : 2
  return new Intl.NumberFormat('en', { style: 'currency', currency, minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value)
}

function range(low: number, high: number, currency: string) {
  const [from, to] = [amount(low, currency), amount(high, currency)]
  return from === to ? from : `${from} – ${to}`
}

/** What an estimate may be called: never money earned unless Google has paid the channel. */
const estimateLabel = (channel: MoneyChannel) => (channel.monetized ? 'Estimated' : 'If monetized')

function useMoney(id: number | undefined, period: Period) {
  const load = useCallback(
    async (signal: AbortSignal) => ({ period, channels: (await api.money(id, period, signal)).channels }),
    [id, period],
  )
  const request = useRequest(load, RELOAD_MS)
  const { refresh } = request
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  return request
}

/** What Google's reply to "Use real revenue" means. Fixed text: nothing from the address. */
const OUTCOMES: Record<string, string> = {
  connected: 'Real revenue turned on.',
  declined: 'Revenue access was not given. Nothing changed.',
  busy: 'An update is in progress. Try again when it finishes.',
  blocked: 'Google blocked or cancelled the sign-in. Nothing changed.',
  denied: 'Sign-in cancelled. Nothing changed.',
  wrong_channel: 'That Google account does not own this channel. Nothing changed.',
  expired: 'The sign-in link expired. Try again.',
  failed: 'Real revenue could not be turned on. Nothing changed.',
}

function useOutcome() {
  const [outcome] = useState(() => new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('revenue'))
  useEffect(() => {
    if (outcome) history.replaceState(history.state, '', window.location.hash.replace(/&revenue=\w+/, ''))
  }, [outcome])
  return outcome ? (OUTCOMES[outcome] ?? OUTCOMES.failed) : null
}

/** The Money tab of a channel page: what its views earn or would earn, and the way to the Partner Program. */
export function ChannelMoney({ id, period, act }: { id: number; period: Period; act: Act }) {
  const { state, reload } = useMoney(id, period)
  const [editing, setEditing] = useState(false)
  const outcome = useOutcome()
  if (state.status === 'error') return <LoadError onRetry={reload} />
  if (state.status === 'loading' || state.data.period !== period) return <Skeleton className="h-64 w-full" />
  const [channel] = state.data.channels
  if (!channel) return null
  if (channel.state === 'feature_off' || channel.state === 'no_youtube') {
    return (
      <p className="text-muted-foreground">
        <StateNote channel={channel} />
      </p>
    )
  }
  const turnOn = () =>
    act(async () => {
      const { url } = await api.connectRevenue(channel.id)
      window.location.assign(url)
    }, 'Opening Google…')
  return (
    <div className="flex flex-col gap-6">
      {outcome && (
        <p role="status" className="text-sm font-semibold">
          {outcome}
        </p>
      )}
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card offset="sm" className="min-w-0 p-4 sm:p-5">
          <section aria-labelledby="money-title" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="money-title" className="text-sm text-muted-foreground">
                <Span channel={channel} period={period} />
              </h2>
              {/* Without any RPM the table asks for it itself. */}
              {!needsRpm(channel) && (
                <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
                  Set RPM
                </Button>
              )}
            </div>
            <Revenue channel={channel} setRpm={() => setEditing(true)} />
            {channel.access === 'off' && (
              <div className="flex flex-wrap items-center gap-3 border-t pt-3">
                <Button size="sm" variant="outline" onClick={turnOn}>
                  Use real revenue
                </Button>
                <p className="text-sm text-muted-foreground">Read-only, from Google</p>
              </div>
            )}
            {channel.access === 'lost' && (
              <div className="flex flex-wrap items-center gap-3 border-t pt-3">
                <p className="text-sm font-semibold">Revenue access lost</p>
                <Button size="sm" variant="outline" onClick={turnOn}>
                  Turn on again
                </Button>
              </div>
            )}
            {channel.error && <p className="border-t pt-3 text-sm text-muted-foreground">{channel.error}</p>}
          </section>
        </Card>
        {channel.partner && <Partner channel={channel} />}
      </div>
      {editing && <RpmDialog channelId={channel.id} name={channel.name} act={act} onClose={() => setEditing(false)} />}
    </div>
  )
}

/** The Money tab of Overview: one card per channel, never added together. */
export function OverviewMoney({ period, channels }: { period: Period; channels: ChannelSummary[] }) {
  const { state, reload } = useMoney(undefined, period)
  if (state.status === 'error') return <LoadError onRetry={reload} />
  if (state.status === 'loading' || state.data.period !== period) return <Skeleton className="h-64 w-full" />
  // The order of the channel list, never by size.
  const rank = (channel: MoneyChannel) => channels.findIndex((item) => item.id === channel.id)
  const found = state.data.channels.filter((channel) => channel.state !== 'no_youtube').sort((a, b) => rank(a) - rank(b))
  if (found.length === 0) return <p className="text-muted-foreground">Money is off for every channel.</p>
  return (
    <ul className="grid items-start gap-6 lg:grid-cols-2 [&>li:only-child]:col-span-full">
      {found.map((channel) => {
        // A channel that is already paid has no way in left to show.
        const tiers = channel.partner?.tiers ?? []
        const paid = channel.monetized || tiers.some((tier) => tier.key === 'full' && tier.reached)
        const next = paid ? undefined : tiers.find((tier) => !tier.reached)
        return (
          <li key={channel.id} className="min-w-0">
            <Card offset="sm" className="flex flex-col gap-3 p-4 sm:p-5">
              <h2 className="flex items-center gap-2 font-semibold">
                <ChannelAvatar name={channel.name} url={channel.avatar_url} />
                <a href={appHref(`#/channels/${channel.id}?tab=money`)} className="rounded-sm underline-offset-4 hover:underline">
                  {channel.name}
                </a>
              </h2>
              <Revenue channel={channel} />
              {next && (
                <div className="border-t pt-3">
                  <Tier tier={next} />
                </div>
              )}
            </Card>
          </li>
        )
      })}
    </ul>
  )
}

const needsRpm = ({ state, lines }: MoneyChannel) =>
  state === 'ok' && lines.length > 0 && lines.every((line) => line.currency === null)

function Span({ channel, period }: { channel: MoneyChannel; period: number }) {
  return (
    <>
      Last {period} days
      {channel.since && ` · from ${day(channel.since)}`}
      {channel.through && ` · up to ${day(channel.through)}`}
    </>
  )
}

const settingsLink = (label: string, section = '') => (
  <a className="font-semibold text-foreground underline underline-offset-4" href={appHref(`#/settings${section}`)}>
    {label}
  </a>
)

function StateNote({ channel }: { channel: MoneyChannel }): ReactNode {
  if (channel.state === 'feature_off') return <>Money is off for this channel in {settingsLink('Settings')}.</>
  if (channel.state === 'no_youtube') return <>Link a YouTube account in {settingsLink('Settings')}.</>
  if (channel.state === 'studio_off') return <>Studio metrics are off for this channel in {settingsLink('Settings')}.</>
  if (channel.state === 'connect') return <>{settingsLink('Connect Google', '?section=connections')} to see views by format.</>
  return 'No figures from Google yet (1 to 2 days).'
}

/** The total, then views, RPM and revenue per format. `setRpm` opens the dialog; without it the link goes to the channel. */
function Revenue({ channel, setRpm }: { channel: MoneyChannel; setRpm?: () => void }) {
  const { total, lines } = channel
  if (channel.state !== 'ok') {
    return (
      <p className="text-muted-foreground">
        <StateNote channel={channel} />
      </p>
    )
  }
  const askRpm = setRpm ? (
    <button type="button" onClick={setRpm} className="rounded-sm text-left font-semibold underline underline-offset-4">
      Set your RPM
    </button>
  ) : (
    <a href={appHref(`#/channels/${channel.id}?tab=money`)} className="rounded-sm font-semibold underline underline-offset-4">
      Set your RPM
    </a>
  )
  const real = lines.some((line) => line.revenue !== null)
  const unset = needsRpm(channel)
  // A row of dashes says nothing: RPM shows once a format has one, or Google explains why not.
  const hasRpm = lines.some((line) => line.rpm_low !== null || line.source === 'google')
  return (
    <>
      {total && (
        <p className="flex flex-wrap items-baseline gap-x-3 tabular-nums">
          <span className="font-heading text-4xl leading-none font-extrabold">
            {total.kind === 'real' ? amount(total.revenue, total.currency) : range(total.low, total.high, total.currency)}
          </span>
          <span className="text-sm font-semibold">{total.kind === 'real' ? 'Real · Google' : estimateLabel(channel)}</span>
        </p>
      )}
      <table className="w-full table-fixed text-sm tabular-nums">
        <thead>
          <tr className="border-b-2 border-foreground">
            <th scope="col" className="w-[24%] py-2 pr-2 text-left">
              <span className="sr-only">Figure</span>
            </th>
            {lines.map((line) => (
              <th key={line.format} scope="col" className="py-2 pl-2 text-left font-semibold">
                {FORMATS[line.format] ?? line.format}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {unset ? (
            <tr className="border-b">
              <th scope="row" className="py-2.5 pr-2 text-left font-semibold">
                {estimateLabel(channel)}
              </th>
              <td colSpan={lines.length} className="py-2.5 pl-2">
                {askRpm}
              </td>
            </tr>
          ) : (
            <Row label={real ? 'Revenue' : total ? 'Estimate' : estimateLabel(channel)} lines={lines}>
              {(line) =>
                line.currency === null ? (
                  askRpm
                ) : (
                  <span className="font-semibold">
                    {line.revenue !== null ? amount(line.revenue, line.currency) : range(line.low!, line.high!, line.currency)}
                  </span>
                )
              }
            </Row>
          )}
          <Row label="Views" lines={lines}>
            {(line) => numbers.format(line.views)}
          </Row>
          {hasRpm && (
            <Row label="RPM" lines={lines}>
              {(line) =>
                line.rpm_low === null ? (
                  <span className="text-muted-foreground">{line.source === 'google' ? 'Under 1,000 views' : 'Not set'}</span>
                ) : (
                  <span className="flex flex-col">
                    <span>{range(line.rpm_low, line.rpm_high!, line.currency!)}</span>
                    <span className="break-words text-muted-foreground">
                      {line.source === 'google' ? 'Google' : line.source === 'channel' ? `From ${line.source_name}` : 'Your RPM'}
                    </span>
                  </span>
                )
              }
            </Row>
          )}
        </tbody>
      </table>
    </>
  )
}

function Row({ label, lines, children }: { label: string; lines: MoneyLine[]; children: (line: MoneyLine) => ReactNode }) {
  return (
    <tr className="border-b align-top last:border-b-0">
      <th scope="row" className="py-2.5 pr-2 text-left font-semibold">
        {label}
      </th>
      {lines.map((line) => (
        <td key={line.format} className="py-2.5 pl-2">
          {children(line)}
        </td>
      ))}
    </tr>
  )
}

function Partner({ channel }: { channel: MoneyChannel }) {
  const { tiers, change } = channel.partner!
  return (
    <Card offset="sm" className="min-w-0 p-4 sm:p-5">
      <section aria-labelledby="partner-title" className="flex flex-col gap-4">
        <h2 id="partner-title" className="text-lg font-semibold">
          Partner Program
        </h2>
        {tiers.map((tier) => (
          <Tier key={tier.key} tier={tier} />
        ))}
        <p className="text-sm text-muted-foreground">
          {change && (
            <>
              From {day(change.on)}: {numbers.format(change.hours)} h or {numbers.format(change.shorts)} Shorts views (
              <ExternalLink href={change.source}>new rules</ExternalLink>).{' '}
            </>
          )}
          ViewFlare's estimate; YouTube Studio decides.
        </p>
      </section>
    </Card>
  )
}

const TIERS = { early: 'Fan funding', full: 'Ad revenue' }

function Tier({ tier }: { tier: PartnerTier }) {
  const { subscribers, uploads, hours, shorts } = tier.goals
  return (
    <div className="flex flex-col gap-2">
      <h3 className="flex flex-wrap items-baseline justify-between gap-x-3">
        <ExternalLink href={tier.source}>{TIERS[tier.key]}</ExternalLink>
        <span className="text-sm text-muted-foreground">
          {tier.reached ? <strong className="text-foreground">Reached</strong> : tier.date && `Around ${month(tier.date)}`}
        </span>
      </h3>
      <Goal label="Subscribers" goal={subscribers} />
      {uploads && <Goal label="Uploads, 90 days" goal={uploads} />}
      <Goal label="Video watch hours, 12 months" goal={hours} />
      <p className="text-xs text-muted-foreground">or</p>
      <Goal label="Shorts views, 90 days" goal={shorts} />
    </div>
  )
}

function Goal({ label, goal }: { label: string; goal: PartnerGoal }) {
  const value = goal.value === null ? null : Math.floor(goal.value)
  return (
    <div className="flex flex-col gap-1 text-sm">
      <p className="flex flex-wrap justify-between gap-x-3">
        <span>{label}</span>
        <span className="tabular-nums">
          {value === null ? <span className="text-muted-foreground">Not yet</span> : <strong>{numbers.format(value)}</strong>} /{' '}
          {numbers.format(goal.target)}
        </span>
      </p>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={goal.target}
        aria-valuenow={value === null ? undefined : Math.min(value, goal.target)}
        className="h-2 overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full bg-foreground" style={{ width: `${Math.min(100, ((value ?? 0) / goal.target) * 100)}%` }} />
      </div>
    </div>
  )
}

function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="rounded-sm font-semibold underline-offset-4 hover:underline">
      {children}
    </a>
  )
}

function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3">
      <p>Money figures could not be loaded.</p>
      <Button size="sm" variant="outline" onClick={onRetry}>
        Try again
      </Button>
    </div>
  )
}
