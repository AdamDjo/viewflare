import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { ArchiveRestore, KeyRound, LoaderCircle, Plus, RotateCw, TriangleAlert } from 'lucide-react'

import { ActionNotices } from '@/components/action-notices'
import { ChannelAvatar } from '@/components/channel-avatar'
import { ChannelLink } from '@/components/channel-link'
import { ChannelMenu, EmailDialog, RenameForm } from '@/components/channel-menu'
import { InstagramStatus } from '@/components/instagram'
import { ConnectionsSection, ErrorLine } from '@/components/connections'
import { Field } from '@/components/field'
import { TabBar } from '@/components/tab-bar'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, DialogTrigger } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { PLATFORM_LABELS } from '@/lib/format'
import { onSetupSignal, openSetupAssistant } from '@/lib/setup-events'
import { api, ApiError, type Account, type Channel, type Feature, type NewChannel } from '@/lib/api'
import { useChannelActions, type Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

const EMPTY_FORM: NewChannel = { youtube_url: '', tiktok_url: '', instagram_url: '', email_alias: '', name: '' }

export function SettingsPage() {
  const load = useCallback((signal: AbortSignal) => api.channels(signal, true), [])
  const { state, reload, refresh } = useRequest(load)
  const { state: featureState } = useRequest(useCallback((signal: AbortSignal) => api.features(signal), []))
  const featureList = featureState.status === 'success' ? featureState.data : []
  // Whether the Google client is ready: then a channel without a sign-in gets a badge.
  const { state: connectionState, refresh: refreshConnections } = useRequest(
    useCallback((signal: AbortSignal) => api.connections(signal), []),
  )
  useEffect(() => onSetupSignal('changed', refreshConnections), [refreshConnections])
  const googleReady = connectionState.status === 'success' && connectionState.data.google.state === 'ready'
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
    if (outcome === 'connected' || outcome === 'added' || outcome === 'archived') {
      say(GOOGLE_OK[outcome], 6000)
    } else {
      fail(GOOGLE_OUTCOMES[outcome] ?? GOOGLE_OUTCOMES.failed)
    }
  }, [say, fail])

  const channels = state.status === 'success' ? state.data : []
  // Look again while a newly connected Instagram account fetches its first posts.
  const pending = channels.some((c) =>
    c.accounts.some((a) => a.instagram && !a.instagram.synced_at && !a.instagram.error && !a.instagram.needs_reconnect && !a.instagram.paused),
  )
  useEffect(() => {
    if (!pending) return
    const timer = setInterval(refresh, 5000)
    return () => clearInterval(timer)
  }, [pending, refresh])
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
        <AddChannelDialog
          googleSetUp={connectionState.status === 'success' && connectionState.data.google.state !== 'not_set_up'}
          onAdded={(name) => {
            reload()
            say(`${name} added.`, 4000)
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
                  googleReady={googleReady}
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
      {state.status !== 'error' && <ConnectionsSection notify={say} />}
    </div>
  )
}

/** Why a channel without Google has no Studio figures. */
const STUDIO_MISSING =
  'Studio stats are missing for this channel: click-through rate, watch time and subscribers gained per video.'

/** What the good outcome words of the Google callback say. */
const GOOGLE_OK: Record<string, string> = {
  connected: "Google connected. Studio metrics arrive with Google's 1 to 2 day delay.",
  added: "Channel added and connected to Google. Studio metrics arrive with Google's 1 to 2 day delay.",
  archived: 'Google connected, but this channel is archived in ViewFlare. Restore it from the Archived tab to see it.',
}

/** What each outcome word of the Google callback says. Fixed text: nothing from the address. */
const GOOGLE_OUTCOMES: Record<string, string> = {
  blocked:
    'Google blocked the sign-in: your Google project is still in Testing. Open Google Auth Platform > Audience and click Publish app, then try again.',
  no_channel: 'This Google account has no YouTube channel. Pick the account that owns your channel, then try again.',
  denied: 'Google was not connected: both read-only permissions are needed.',
  wrong_channel: 'That Google account does not own this YouTube channel. Pick the right account, then connect again.',
  expired: 'The sign-in link expired. Choose Connect Google again.',
  failed: 'Google could not be connected. Try again.',
}

type Tab = 'channels' | 'archived'

const asksToAdd = () => new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('add') === 'channel'

function AddChannelDialog({ onAdded, googleSetUp }: { onAdded: (name: string) => void; googleSetUp: boolean }) {
  // `#/settings?add=channel`, from the channel menu of any page, opens it at once.
  const [open, setOpen] = useState(asksToAdd)
  const [mode, setMode] = useState<'choose' | 'link'>('choose')
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  // Asked once: a reload or Back must not open it again.
  useEffect(() => {
    if (!asksToAdd()) return
    const [path, query] = window.location.hash.split('?')
    const params = new URLSearchParams(query)
    params.delete('add')
    history.replaceState(history.state, '', params.size > 0 ? `${path}?${params}` : path)
  }, [])

  async function connectWithGoogle() {
    if (!googleSetUp) {
      // Google needs its keys first: the assistant takes the user through them.
      setOpen(false)
      openSetupAssistant()
      return
    }
    setStarting(true)
    setError(null)
    try {
      const { url } = await api.connectGoogleNew()
      window.location.assign(url)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught))
      setStarting(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (next) {
          setMode('choose')
          setError(null)
        }
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <Plus aria-hidden="true" />
          Add a channel
        </Button>
      </DialogTrigger>
      <DialogContent>
        {mode === 'link' ? (
          <AddChannelForm
            onAdded={(name) => {
              setOpen(false)
              onAdded(name)
            }}
          />
        ) : (
          <>
            <DialogHeader
              title="Add a channel"
              help="Sign in with Google and pick your YouTube channel: it is added and connected in one go, with all its stats."
            />
            <DialogBody className="items-start gap-3">
              <Button size="lg" onClick={() => void connectWithGoogle()} disabled={starting}>
                {starting ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <KeyRound aria-hidden="true" />}
                Connect with Google
              </Button>
              <ErrorLine message={error} />
              <button
                type="button"
                onClick={() => setMode('link')}
                className="text-sm text-muted-foreground underline underline-offset-2 hover:text-foreground"
              >
                Or paste a link (public stats only)
              </button>
            </DialogBody>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

function AddChannelForm({ onAdded }: { onAdded: (name: string) => void }) {
  const [form, setForm] = useState<NewChannel>(EMPTY_FORM)
  const [error, setError] = useState<ApiError | null>(null)
  const [saving, setSaving] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)

  const update = (field: keyof NewChannel) => (value: string) => setForm((current) => ({ ...current, [field]: value }))
  const fieldError = (field: keyof NewChannel) => (error?.field === field ? error.message : undefined)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    try {
      const channel = await api.createChannel(form)
      setForm(EMPTY_FORM)
      onAdded(channel.name)
    } catch (caught) {
      const failure = caught instanceof ApiError ? caught : new ApiError(String(caught))
      setError(failure)
      // Send keyboard and screen reader users to the field that needs fixing.
      if (failure.field) formRef.current?.querySelector<HTMLInputElement>(`[name="${failure.field}"]`)?.focus()
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <DialogHeader
        title="Add a channel"
        help="Paste the links of the accounts you publish under. ViewFlare reads the name, avatar, banner and description from YouTube. TikTok and Instagram links are kept and shown until those platforms are connected."
      />

      <DialogBody asChild>
        <form ref={formRef} onSubmit={submit} noValidate>
          <Field
            name="youtube_url"
            label="YouTube link"
            placeholder="https://www.youtube.com/@yourchannel"
            hint="The @handle link or the /channel/UC… link."
            value={form.youtube_url}
            onChange={update('youtube_url')}
            error={fieldError('youtube_url')}
          />
          <div className="grid gap-5 sm:grid-cols-2">
            <Field
              name="tiktok_url"
              label="TikTok link"
              placeholder="https://www.tiktok.com/@yourname"
              value={form.tiktok_url}
              onChange={update('tiktok_url')}
              error={fieldError('tiktok_url')}
            />
            <Field
              name="instagram_url"
              label="Instagram link"
              placeholder="https://www.instagram.com/yourname"
              value={form.instagram_url}
              onChange={update('instagram_url')}
              error={fieldError('instagram_url')}
            />
          </div>
          <div className="grid gap-5 sm:grid-cols-2">
            <Field
              name="email_alias"
              label="Contact email"
              type="email"
              placeholder="channel@example.com"
              hint="Optional. Unread emails to this address are counted later."
              value={form.email_alias}
              onChange={update('email_alias')}
              error={fieldError('email_alias')}
            />
            <Field
              name="name"
              label="Name"
              hint="Optional with a YouTube link: its name is used."
              value={form.name}
              onChange={update('name')}
              error={fieldError('name')}
            />
          </div>

          <ErrorLine message={error && !error.field ? error.message : null} />

          <DialogFooter>
            <Button type="submit" size="lg" disabled={saving}>
              {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Plus aria-hidden="true" />}
              {saving ? 'Adding…' : 'Add channel'}
            </Button>
          </DialogFooter>
        </form>
      </DialogBody>
    </>
  )
}

function ChannelRow({
  channel,
  others,
  featureList,
  act,
  googleReady,
}: {
  channel: Channel
  others: Channel[]
  featureList: Feature[]
  act: Act
  googleReady: boolean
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
            <AccountLine
              key={account.id}
              account={account}
              channel={channel}
              act={act}
              googleReady={googleReady}
            />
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

function AccountLine({
  account,
  channel,
  act,
  googleReady,
}: {
  account: Account
  channel: Channel
  act: Act
  googleReady: boolean
}) {
  const label = account.handle ?? account.platform_id ?? account.url ?? ''
  const platform = PLATFORM_LABELS[account.platform]
  const isArchived = account.archived_at !== null
  const muted = isArchived || account.platform_id === null
  const connect = () =>
    act(async () => {
      const { url } = await api.connectGoogle(channel.id)
      window.location.assign(url)
    }, 'Opening Google…')

  return (
    <li className="flex flex-wrap items-center gap-x-1.5">
      <span className="font-medium">{platform}</span>
      <span className={cn(muted && 'text-muted-foreground')}>{label}</span>
      {googleReady && account.platform === 'youtube' && account.platform_id !== null && account.google?.connected === false && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={connect}
              className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              Google not connected
            </button>
          </TooltipTrigger>
          <TooltipContent className="flex-col items-start">
            <span>{STUDIO_MISSING}</span>
            <span>Click to connect Google.</span>
          </TooltipContent>
        </Tooltip>
      )}
      {account.google?.connected &&
        (account.google.needs_reconnect ? (
          <button
            type="button"
            onClick={connect}
            className="min-h-6 rounded-sm font-semibold text-destructive underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
          >
            Reconnect Google
          </button>
        ) : (
          <span className="text-muted-foreground">
            {/* On a phone it takes its own line, where a leading dot reads as a stray mark. */}
            <span className="max-sm:hidden">· </span>Google connected
          </span>
        ))}
      {isArchived ? (
        <span className="text-muted-foreground">· Archived</span>
      ) : account.platform === 'instagram' ? (
        <InstagramStatus account={account} />
      ) : (
        account.platform_id === null && <span className="text-muted-foreground">· Not connected</span>
      )}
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
