import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react'
import {
  Archive,
  ArchiveRestore,
  ArrowRightLeft,
  Check,
  Ellipsis,
  ExternalLink,
  KeyRound,
  LoaderCircle,
  Mail,
  Pencil,
  Plus,
  RotateCw,
  Unplug,
  TriangleAlert,
} from 'lucide-react'

import { ConnectionsSection } from '@/components/connections'
import { onSetupSignal, openSetupAssistant } from '@/lib/setup-events'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { api, ApiError, type Account, type Channel, type Feature, type NewChannel, type Platform } from '@/lib/api'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

const PLATFORM_LABELS: Record<Platform, string> = {
  youtube: 'YouTube',
  tiktok: 'TikTok',
  instagram: 'Instagram',
}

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
  const [notice, setNotice] = useState<string>('')
  const [failure, setFailure] = useState<string | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [tab, setTab] = useState<Tab>('channels')
  const noticeTimer = useRef<ReturnType<typeof setTimeout>>(undefined)

  // Google sends the browser back here with the outcome word in the address.
  useEffect(() => {
    const outcome = new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('google')
    if (!outcome) return
    history.replaceState(null, '', '#/settings')
    if (outcome === 'connected' || outcome === 'added' || outcome === 'archived') {
      setNotice(GOOGLE_OK[outcome])
      noticeTimer.current = setTimeout(() => setNotice(''), 6000)
    } else {
      setFailure(GOOGLE_OUTCOMES[outcome] ?? GOOGLE_OUTCOMES.failed)
    }
  }, [])

  /** Show a small confirmation that fades after a few seconds. */
  const say = useCallback((text: string) => {
    setNotice(text)
    clearTimeout(noticeTimer.current)
    noticeTimer.current = setTimeout(() => setNotice(''), 5000)
  }, [])

  /** Run one change, then reload the list quietly and say what happened. */
  const act = useCallback(
    async (change: () => Promise<unknown>, done: string) => {
      setFailure(null)
      setNotice('')
      clearTimeout(noticeTimer.current)
      try {
        await change()
        setNotice(done)
        noticeTimer.current = setTimeout(() => setNotice(''), 4000)
        refresh()
        // The menu or form that started the change may be gone: keep focus on the list.
        headingRef.current?.focus()
        return true
      } catch (caught) {
        setFailure(caught instanceof Error ? caught.message : String(caught))
        return false
      }
    },
    [refresh],
  )

  const channels = state.status === 'success' ? state.data : []
  const active = channels.filter((channel) => channel.archived_at === null)
  const archived = channels.filter((channel) => channel.archived_at !== null)

  const tabs: { id: Tab; label: string }[] = [
    { id: 'channels', label: 'Channels' },
    ...(archived.length > 0 ? [{ id: 'archived' as Tab, label: `Archived (${archived.length})` }] : []),
  ]
  // The archived tab disappears once its last channel is restored.
  const current = tabs.some((item) => item.id === tab) ? tab : 'channels'

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {tabs.length > 1 ? (
          <TabBar tabs={tabs} current={current} onChange={setTab} />
        ) : (
          <h2 className="text-lg font-semibold">Channels</h2>
        )}
        <AddChannelDialog
          googleSetUp={connectionState.status === 'success' && connectionState.data.google.state !== 'not_set_up'}
          onAdded={(name) => {
            reload()
            setNotice(`${name} added.`)
            clearTimeout(noticeTimer.current)
            noticeTimer.current = setTimeout(() => setNotice(''), 4000)
          }}
        />
      </div>
      <p
        role="status"
        className={cn(
          notice
            ? 'fixed inset-x-4 bottom-4 z-50 mx-auto w-fit max-w-md rounded-md border border-border bg-popover px-4 py-2.5 text-sm text-popover-foreground shadow-md'
            : 'sr-only',
        )}
      >
        {notice}
      </p>
      {failure && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {failure}
        </p>
      )}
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
            <ul className="flex flex-col">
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
          <ul className="flex flex-col">
            {archived.map((channel) => (
              <ArchivedChannelRow key={channel.id} channel={channel} act={act} />
            ))}
          </ul>
        </section>
      )}
      <ConnectionsSection notify={say} />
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

function TabBar({
  tabs,
  current,
  onChange,
}: {
  tabs: { id: Tab; label: string }[]
  current: Tab
  onChange: (tab: Tab) => void
}) {
  function move(event: React.KeyboardEvent, index: number) {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    event.preventDefault()
    const next = tabs[(index + step + tabs.length) % tabs.length]
    onChange(next.id)
    document.getElementById(`tab-${next.id}`)?.focus()
  }

  return (
    <div role="tablist" aria-label="Settings sections" className="flex gap-1 overflow-x-auto overflow-y-hidden">
      {tabs.map((item, index) => {
        const selected = item.id === current
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            id={`tab-${item.id}`}
            aria-selected={selected}
            aria-controls={`panel-${item.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => move(event, index)}
            className={cn(
              '-mb-px shrink-0 border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap',
              selected
                ? 'border-primary text-foreground'
                : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {item.label}
          </button>
        )
      })}
    </div>
  )
}

type Act = (change: () => Promise<unknown>, done: string) => Promise<boolean>

function AddChannelDialog({ onAdded, googleSetUp }: { onAdded: (name: string) => void; googleSetUp: boolean }) {
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState<'choose' | 'link'>('choose')
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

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
          <div className="flex flex-col gap-5 p-6 pr-12 sm:p-8 sm:pr-14">
            <div className="flex flex-col gap-2">
              <DialogTitle className="text-lg font-semibold">Add a channel</DialogTitle>
              <DialogDescription className="max-w-[60ch] text-pretty text-muted-foreground">
                Sign in with Google and pick your YouTube channel: it is added and connected in one go, with all its
                stats.
              </DialogDescription>
            </div>
            <div className="flex flex-col items-start gap-3">
              <Button size="lg" onClick={() => void connectWithGoogle()} disabled={starting}>
                {starting ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <KeyRound aria-hidden="true" />}
                Connect with Google
              </Button>
              {error && (
                <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  {error}
                </p>
              )}
              <button
                type="button"
                onClick={() => setMode('link')}
                className="text-sm text-muted-foreground underline underline-offset-2 hover:text-foreground"
              >
                Or paste a link (public stats only)
              </button>
            </div>
          </div>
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
    <div>
      <div className="flex flex-col gap-2 p-6 pb-0 pr-12 sm:p-8 sm:pb-0 sm:pr-14">
        <DialogTitle className="text-lg font-semibold">Add a channel</DialogTitle>
        <DialogDescription className="max-w-[60ch] text-pretty text-muted-foreground">
          Paste the links of the accounts you publish under. ViewFlare reads the name, avatar, banner
          and description from YouTube. TikTok and Instagram links are kept and shown until those
          platforms are connected.
        </DialogDescription>
      </div>

      <form ref={formRef} onSubmit={submit} noValidate className="flex flex-col gap-5 p-6 sm:p-8">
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

        {error && !error.field && (
          <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {error.message}
          </p>
        )}

        <div className="flex flex-col gap-3 border-t border-border pt-5 sm:flex-row sm:items-center">
          <Button type="submit" size="lg" disabled={saving}>
            {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Plus aria-hidden="true" />}
            {saving ? 'Adding…' : 'Add channel'}
          </Button>
        </div>
      </form>
    </div>
  )
}

type FieldProps = {
  name: keyof NewChannel
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  hint?: string
  error?: string
  type?: string
}

function Field({ name, label, value, onChange, placeholder, hint, error, type = 'url' }: FieldProps) {
  const id = useId()
  const hintId = `${id}-hint`
  const errorId = `${id}-error`
  const describedBy = [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(' ') || undefined

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <Input
        id={id}
        name={name}
        type={type === 'url' ? 'text' : type}
        inputMode={type === 'url' ? 'url' : undefined}
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className="h-9"
      />
      {error && (
        <p id={errorId} className="text-sm text-destructive">
          {error}
        </p>
      )}
      {hint && (
        <p id={hintId} className="text-sm text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  )
}

function ChannelAvatar({ channel }: { channel: Channel }) {
  return channel.avatar_url ? (
    <img
      src={channel.avatar_url}
      alt=""
      referrerPolicy="no-referrer"
      className="size-12 shrink-0 rounded-md bg-muted object-cover"
    />
  ) : (
    <div aria-hidden="true" className="flex size-12 shrink-0 items-center justify-center rounded-md bg-muted font-semibold text-muted-foreground">
      {channel.name.slice(0, 1).toUpperCase()}
    </div>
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
      <ChannelAvatar channel={channel} />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {renaming ? (
          <RenameForm channel={channel} onDone={() => setRenaming(false)} act={act} />
        ) : (
          <div className="flex items-start gap-2">
            <h3 className="min-w-0 flex-1 truncate text-lg leading-tight font-semibold">{channel.name}</h3>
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

/** The one menu of a channel: rename, its features, its accounts, archive. */
function ChannelMenu({
  channel,
  others,
  featureList,
  act,
  onRename,
  onEditEmail,
}: {
  channel: Channel
  others: Channel[]
  featureList: Feature[]
  act: Act
  onRename: () => void
  onEditEmail: () => void
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="-my-1 size-8" aria-label={`Actions for ${channel.name}`}>
          <Ellipsis aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuItem onSelect={onRename}>
          <Pencil aria-hidden="true" />
          Rename
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={onEditEmail}>
          <Mail aria-hidden="true" />
          Channel email
        </DropdownMenuItem>
        <GoogleMenuItems channel={channel} act={act} />
        {featureList.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Features</DropdownMenuLabel>
            {featureList.map((feature) => {
              const on = channel.features[feature.key] ?? true
              return (
                <DropdownMenuCheckboxItem
                  key={feature.key}
                  checked={on}
                  // Stay open, so several features can be changed in one go.
                  onSelect={(event) => event.preventDefault()}
                  onCheckedChange={() =>
                    act(
                      () => api.updateFeatures(channel.id, { [feature.key]: !on }),
                      `${feature.label} turned ${on ? 'off' : 'on'} for ${channel.name}.`,
                    )
                  }
                >
                  <span className="flex flex-col">
                    {feature.label}
                    <span className="text-xs font-normal text-muted-foreground">{feature.description}</span>
                  </span>
                </DropdownMenuCheckboxItem>
              )
            })}
          </>
        )}
        {channel.accounts.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Accounts</DropdownMenuLabel>
            {channel.accounts.map((account) => (
              <AccountMenu key={account.id} account={account} others={others} act={act} />
            ))}
          </>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={() => act(() => api.updateChannel(channel.id, { archived: true }), `${channel.name} archived.`)}
        >
          <Archive aria-hidden="true" />
          Archive channel
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Connect, reconnect or disconnect Google, for the channel's YouTube account. */
function GoogleMenuItems({ channel, act }: { channel: Channel; act: Act }) {
  const account = channel.accounts.find(
    (a) => a.platform === 'youtube' && a.platform_id !== null && a.archived_at === null,
  )
  if (!account?.google) return null
  const { connected, needs_reconnect: broken } = account.google
  return (
    <>
      <DropdownMenuItem
        onSelect={() =>
          act(async () => {
            const { url } = await api.connectGoogle(channel.id)
            window.location.assign(url)
          }, 'Opening Google…')
        }
      >
        <KeyRound aria-hidden="true" />
        {connected ? (broken ? 'Reconnect Google' : 'Connect Google again') : 'Connect Google'}
      </DropdownMenuItem>
      {connected && (
        <DropdownMenuItem
          onSelect={() => act(() => api.disconnectGoogle(channel.id), `Google disconnected from ${channel.name}.`)}
        >
          <Unplug aria-hidden="true" />
          Disconnect Google
        </DropdownMenuItem>
      )}
    </>
  )
}

function RenameForm({ channel, onDone, act }: { channel: Channel; onDone: () => void; act: Act }) {
  const [name, setName] = useState(channel.name)
  const [saving, setSaving] = useState(false)
  const id = useId()

  async function submit(event: FormEvent) {
    event.preventDefault()
    const trimmed = name.trim()
    if (trimmed === channel.name) return onDone()
    setSaving(true)
    const saved = await act(() => api.updateChannel(channel.id, { name: trimmed }), `${channel.name} renamed to ${trimmed}.`)
    setSaving(false)
    if (saved) onDone()
  }

  return (
    <form
      onSubmit={submit}
      onKeyDown={(event) => event.key === 'Escape' && onDone()}
      className="flex flex-col gap-2 sm:flex-row sm:items-center"
    >
      <label htmlFor={id} className="sr-only">
        New name for {channel.name}
      </label>
      <Input
        id={id}
        autoFocus
        autoComplete="off"
        maxLength={100}
        value={name}
        onChange={(event) => setName(event.target.value)}
        className="h-9 sm:max-w-xs"
      />
      <div className="flex gap-2">
        <Button type="submit" disabled={saving || !name.trim()}>
          {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
          Save
        </Button>
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

/** Add, change or remove the address whose unread emails are counted for a channel. */
function EmailDialog({ channel, onClose, act }: { channel: Channel; onClose: () => void; act: Act }) {
  const suggested = channel.email_alias ? null : channel.email_suggestion
  const [email, setEmail] = useState(channel.email_alias ?? suggested ?? '')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const id = useId()

  async function submit(event: FormEvent) {
    event.preventDefault()
    const trimmed = email.trim()
    setSaving(true)
    setError(null)
    try {
      await api.updateChannel(channel.id, { email_alias: trimmed })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught))
      setSaving(false)
      return
    }
    const message = trimmed ? `Email of ${channel.name} saved.` : `Email of ${channel.name} removed.`
    await act(() => Promise.resolve(), message)
    onClose()
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-md">
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <DialogTitle className="pr-8 text-lg font-semibold">Channel email</DialogTitle>
          <DialogDescription className="text-pretty text-muted-foreground">
            Unread emails sent to this address are counted for {channel.name}. Leave it empty to remove it.
          </DialogDescription>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={id} className="text-sm font-medium">
              Email address
            </label>
            <Input
              id={id}
              type="email"
              autoFocus
              autoComplete="off"
              placeholder="channel@example.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={`${id}-help`}
            />
            {error ? (
              <p id={`${id}-help`} role="alert" className="flex items-start gap-2 text-sm text-destructive">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                {error}
              </p>
            ) : (
              <p id={`${id}-help`} className="text-sm text-muted-foreground">
                {suggested ? 'Found in the channel description: check it, then save.' : 'YouTube does not share it, so type it once.'}
              </p>
            )}
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={saving}>
              {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
              Save
            </Button>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function accountName(account: Account) {
  return `${PLATFORM_LABELS[account.platform]} ${account.handle ?? account.platform_id ?? ''}`.trim()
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

  return (
    <li className="flex items-center gap-1.5">
      <span className="font-medium">{platform}</span>
      {account.url ? (
        <a
          href={account.url}
          target="_blank"
          rel="noreferrer"
          className={cn('inline-flex items-center gap-1 underline-offset-4 hover:underline', muted && 'text-muted-foreground')}
        >
          {label}
          <ExternalLink className="size-3.5" aria-hidden="true" />
          <span className="sr-only">(opens {platform} in a new tab)</span>
        </a>
      ) : (
        <span className="text-muted-foreground">{label}</span>
      )}
      {googleReady && account.platform === 'youtube' && account.platform_id !== null && account.google?.connected === false && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={() =>
                act(async () => {
                  const { url } = await api.connectGoogle(channel.id)
                  window.location.assign(url)
                }, 'Opening Google…')
              }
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
      {account.google?.connected && (
        <span className={account.google.needs_reconnect ? 'text-destructive' : 'text-muted-foreground'}>
          · {account.google.needs_reconnect ? 'Reconnect Google' : 'Google connected'}
        </span>
      )}
      {isArchived ? (
        <span className="text-muted-foreground">· Archived</span>
      ) : (
        account.platform_id === null && <span className="text-muted-foreground">· Not connected</span>
      )}
    </li>
  )
}

function AccountMenu({ account, others, act }: { account: Account; others: Channel[]; act: Act }) {
  const name = accountName(account)
  const isArchived = account.archived_at !== null

  return (
    <DropdownMenuSub>
      <DropdownMenuSubTrigger>{name}</DropdownMenuSubTrigger>
      <DropdownMenuSubContent>
        <DropdownMenuSub>
          <DropdownMenuSubTrigger disabled={others.length === 0}>
            <ArrowRightLeft aria-hidden="true" />
            Move to
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent>
            {others.map((target) => (
              <DropdownMenuItem
                key={target.id}
                onSelect={() => act(() => api.updateAccount(account.id, { channel_id: target.id }), `${name} moved to ${target.name}.`)}
              >
                {target.name}
              </DropdownMenuItem>
            ))}
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        <DropdownMenuItem
          onSelect={() =>
            act(() => api.updateAccount(account.id, { archived: !isArchived }), `${name} ${isArchived ? 'restored' : 'archived'}.`)
          }
        >
          {isArchived ? <ArchiveRestore aria-hidden="true" /> : <Archive aria-hidden="true" />}
          {isArchived ? 'Restore account' : 'Archive account'}
        </DropdownMenuItem>
      </DropdownMenuSubContent>
    </DropdownMenuSub>
  )
}

function ArchivedChannelRow({ channel, act }: { channel: Channel; act: Act }) {
  const count = channel.accounts.length
  return (
    <li className="flex items-center gap-4 border-t border-border py-4 last:border-b">
      <ChannelAvatar channel={channel} />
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
