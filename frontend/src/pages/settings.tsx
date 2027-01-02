import { useCallback, useEffect, useRef, useState } from 'react'
import { ArchiveRestore, Plus, RotateCw, TriangleAlert } from 'lucide-react'

import { AccountLine } from '@/components/account-line'
import { ActionNotices } from '@/components/action-notices'
import { ChannelDialog } from '@/components/add-channel'
import { ChannelAvatar } from '@/components/channel-avatar'
import { ChannelLink } from '@/components/channel-link'
import { ChannelMenu, EmailDialog, RenameForm } from '@/components/channel-menu'
import { ConnectionsSection } from '@/components/connections'
import { NetworkSwitches } from '@/components/network-switches'
import { People } from '@/components/people'
import { TabBar } from '@/components/tab-bar'
import { Updates } from '@/components/updates'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type Channel, type Feature } from '@/lib/api'
import { usePendingInstagram } from '@/lib/networks'
import { onSetupSignal } from '@/lib/setup-events'
import { useChannelActions, type Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'

export function SettingsPage() {
  const load = useCallback((signal: AbortSignal) => api.channels(signal, true), [])
  const { state, reload, refresh } = useRequest(load)
  const { state: featureState, refresh: refreshFeatures } = useRequest(
    useCallback((signal: AbortSignal) => api.features(signal), []),
  )
  useEffect(() => onSetupSignal('channels', refreshFeatures), [refreshFeatures])
  const featureList = featureState.status === 'success' ? featureState.data : []
  useEffect(() => onSetupSignal('channels', refresh), [refresh])
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [tab, setTab] = useState<Tab>('channels')
  // The menu or form that started the change may be gone: keep focus on the list.
  const onChanged = useCallback(() => {
    refresh()
    headingRef.current?.focus()
  }, [refresh])
  const { act, say, fail, notice, failure } = useChannelActions(onChanged)

  useEffect(() => {
    const query = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
    if (query.get('section') !== 'connections') return
    const frame = requestAnimationFrame(() => {
      const heading = document.getElementById('connections-heading')
      heading?.focus({ preventScroll: true })
      heading?.scrollIntoView()
    })
    return () => cancelAnimationFrame(frame)
  }, [])

  // Google sends the browser back here with the outcome word in the address.
  useEffect(() => {
    const outcome = new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('google')
    if (!outcome) return
    history.replaceState(null, '', '#/settings')
    if (outcome === 'connected' || outcome === 'archived') {
      say(GOOGLE_OK[outcome], 6000)
    } else if (outcome !== 'added' && outcome !== 'linked') {
      fail(GOOGLE_OUTCOMES[outcome] ?? GOOGLE_OUTCOMES.failed)
    }
  }, [say, fail])

  const channels = state.status === 'success' ? state.data : []
  usePendingInstagram(channels, refresh)
  const syncing = channels.some((channel) => !channel.archived_at && channel.accounts.some(
    ({ google, archived_at }) => !archived_at && (google?.sync_pending || google?.reporting_pending),
  ))
  useEffect(() => {
    if (!syncing) return
    const timer = window.setInterval(refresh, 10_000)
    return () => window.clearInterval(timer)
  }, [syncing, refresh])
  const active = channels.filter((channel) => channel.archived_at === null)
  const archived = channels.filter((channel) => channel.archived_at !== null)

  const tabs: { id: Tab; label: string }[] = [
    { id: 'channels', label: 'Channels' },
    ...(archived.length > 0 ? [{ id: 'archived' as Tab, label: `Archived (${archived.length})` }] : []),
  ]
  // The archived tab disappears once its last channel is restored.
  const current = tabs.some((item) => item.id === tab) ? tab : 'channels'

  return (
    <div className="flex w-full flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {tabs.length > 1 ? (
          <TabBar label="Settings sections" tabs={tabs} current={current} onChange={setTab} />
        ) : (
          <h2 className="font-heading text-2xl leading-none font-extrabold uppercase">Channels</h2>
        )}
        <AddChannel
          onAdded={(name) => {
            reload()
            say(`${name} saved.`, 4000)
          }}
        />
      </div>
      <ActionNotices notice={notice} failure={failure} />
      {current === 'channels' && (
        <section role="tabpanel" id="panel-channels" aria-labelledby="tab-channels" className="flex flex-col gap-4">
          <h2 ref={headingRef} tabIndex={-1} className="sr-only outline-none">
            Your channels
          </h2>
          {state.status === 'loading' && <ChannelsSkeleton />}
          {state.status === 'error' && <LoadError onRetry={reload} />}
          {state.status === 'success' && active.length === 0 && (
            <p className="text-muted-foreground">No channel yet. Use "Add a channel" to add the first one.</p>
          )}
          {active.length > 0 && (
            <ul className="frame flex flex-col px-3 sm:px-4 [&>li:first-child]:border-t-0 [&>li:last-child]:border-b-0">
              {active.map((channel) => (
                <ChannelRow
                  key={channel.id}
                  channel={channel}
                  others={active.filter((c) => c.id !== channel.id)}
                  featureList={featureList}
                  act={act}
                />
              ))}
            </ul>
          )}
        </section>
      )}
      {current === 'archived' && (
        <section role="tabpanel" id="panel-archived" aria-labelledby="tab-archived" className="flex flex-col gap-4">
          <p className="max-w-[60ch] text-pretty text-muted-foreground">
            Hidden from the dashboard. Accounts and history are kept.
          </p>
          <ul className="frame flex flex-col px-3 sm:px-4 [&>li:first-child]:border-t-0 [&>li:last-child]:border-b-0">
            {archived.map((channel) => (
              <ArchivedChannelRow key={channel.id} channel={channel} act={act} />
            ))}
          </ul>
        </section>
      )}
      {/* With the whole API down, one message and its retry are enough. */}
      {state.status !== 'error' && <NetworkSwitches say={say} />}
      {state.status !== 'error' && <ConnectionsSection notify={say} />}
      {state.status !== 'error' && <Updates />}
      {state.status !== 'error' && <People say={say} />}
    </div>
  )
}

/** What the good outcome words of the Google callback say. */
const GOOGLE_OK: Record<string, string> = {
  connected: "Google connected. Studio metrics arrive with Google's 1 to 2 day delay.",
  archived: 'Google connected, but this channel is archived in ViewFlare. Restore it from the Archived tab to see it.',
}

/** What each outcome word of the Google callback says. Fixed text: nothing from the address. */
const GOOGLE_OUTCOMES: Record<string, string> = {
  busy: 'An update is in progress. Try connecting again when it finishes.',
  blocked: 'Google denied access. If the project is in Testing, ask its owner to add your Google address under Audience → Test users.',
  no_channel: 'This Google account has no YouTube channel. Pick the account that owns your channel, then try again.',
  denied: 'Google was not connected: both read-only permissions are needed.',
  taken: 'That YouTube channel already belongs to another channel here. Nothing was changed.',
  has_youtube: 'This channel already has a YouTube account.',
  limit: "You've reached your limit of YouTube channels.",
  wrong_channel: 'That Google account does not own this YouTube channel. Pick the right account, then connect again.',
  expired: 'The sign-in link expired. Choose Connect Google again.',
  failed: 'Google could not be connected. Try again.',
}

type Tab = 'channels' | 'archived'

const hashQuery = () => new URLSearchParams(window.location.hash.split('?')[1] ?? '')

/** The "Add a channel" button and its dialog, which also opens by itself from the address. */
function AddChannel({ onAdded }: { onAdded: (name: string) => void }) {
  // `#/settings?add=channel`, from the channel menu of any page, opens it at once; Google sends
  // the browser back with the channel it added, to go on with it.
  const [open, setOpen] = useState<{ addedId?: number; youtube?: boolean } | null>(() => {
    const query = hashQuery()
    const added = Number(query.get('channel'))
    if (['added', 'linked'].includes(query.get('google') ?? '') && added > 0) return { addedId: added }
    return query.get('add') === 'channel' ? {} : null
  })

  // Asked once: a reload or Back must not open it again.
  useEffect(() => {
    if (hashQuery().get('add') !== 'channel') return
    const [path] = window.location.hash.split('?')
    const params = hashQuery()
    params.delete('add')
    history.replaceState(history.state, '', params.size > 0 ? `${path}?${params}` : path)
  }, [])

  return (
    <>
      <Button onClick={() => setOpen({})}>
        <Plus aria-hidden="true" />
        Add a channel
      </Button>
      {open && (
        <ChannelDialog
          key={open.addedId ?? 'new'}
          addedId={open.addedId}
          startWithYouTube={open.youtube}
          onNextChannel={(channel) => {
            onAdded(channel.name)
            setOpen({ youtube: true })
          }}
          onClose={(changed) => {
            setOpen(null)
            if (changed) onAdded(changed.name)
          }}
        />
      )}
    </>
  )
}

function ChannelRow({
  channel,
  others,
  featureList,
  act,
}: {
  channel: Channel
  others: Channel[]
  featureList: Feature[]
  act: Act
}) {
  const [renaming, setRenaming] = useState(false)
  const [editingEmail, setEditingEmail] = useState(false)
  const off = featureList.filter((feature) => channel.features[feature.key] === false)

  return (
    <li className="flex gap-4 border-t border-border py-4 last:border-b">
      <ChannelAvatar name={channel.name} url={channel.avatar_url} className="size-12 rounded-md text-base" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {renaming ? (
          <RenameForm channel={channel} onDone={() => setRenaming(false)} act={act} />
        ) : (
          <div className="flex items-start gap-2">
            <h3 className="min-w-0 flex-1 truncate text-lg leading-tight font-semibold">
              <ChannelLink id={channel.id} name={channel.name} />
            </h3>
            <ChannelMenu
              channel={channel}
              others={others}
              featureList={featureList}
              act={act}
              onRename={() => setRenaming(true)}
              onEditEmail={() => setEditingEmail(true)}
            />
          </div>
        )}
        {editingEmail && <EmailDialog channel={channel} onClose={() => setEditingEmail(false)} act={act} />}
        {channel.description && (
          <p className="line-clamp-1 max-w-[60ch] text-sm text-muted-foreground">{channel.description}</p>
        )}
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {channel.accounts.map((account) => (
            <AccountLine key={account.id} account={account} channel={channel} />
          ))}
        </ul>
        {off.length > 0 && (
          <ul aria-label="Features turned off" className="mt-1 flex flex-wrap gap-1.5">
            {off.map((feature) => (
              <li key={feature.key} className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
                {feature.label}: off
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}

function ArchivedChannelRow({ channel, act }: { channel: Channel; act: Act }) {
  const count = channel.accounts.length
  return (
    <li className="flex items-center gap-4 border-t border-border py-4 last:border-b">
      <ChannelAvatar name={channel.name} url={channel.avatar_url} className="size-12 rounded-md text-base" />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <h3 className="truncate leading-tight font-semibold text-muted-foreground">{channel.name}</h3>
        <p className="text-sm text-muted-foreground">
          {count} {count === 1 ? 'account' : 'accounts'} kept
        </p>
      </div>
      <Button
        variant="outline"
        onClick={() => act(() => api.updateChannel(channel.id, { archived: false }), `${channel.name} restored.`)}
      >
        <ArchiveRestore aria-hidden="true" />
        Restore
      </Button>
    </li>
  )
}

function ChannelsSkeleton() {
  return (
    <div role="status" aria-label="Loading channels" className="flex flex-col gap-3">
      <Skeleton className="h-20 w-full" />
      <Skeleton className="h-20 w-full" />
    </div>
  )
}

function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-4 rounded-lg border border-destructive/40 bg-destructive/5 p-6 sm:flex-row sm:items-center"
    >
      <TriangleAlert className="size-5 shrink-0 text-destructive" aria-hidden="true" />
      <p className="flex-1 text-sm">Can't load your channels from the ViewFlare API.</p>
      <Button variant="outline" onClick={onRetry}>
        <RotateCw />
        Try again
      </Button>
    </div>
  )
}
