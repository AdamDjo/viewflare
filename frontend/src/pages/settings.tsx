import { useCallback, useId, useRef, useState, type FormEvent } from 'react'
import { LoaderCircle, Plus, RotateCw, TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, ApiError, type Account, type Channel, type NewChannel, type Platform } from '@/lib/api'
import { useRequest } from '@/lib/use-request'

const PLATFORM_LABELS: Record<Platform, string> = {
  youtube: 'YouTube',
  tiktok: 'TikTok',
  instagram: 'Instagram',
}

const EMPTY_FORM: NewChannel = { youtube_url: '', tiktok_url: '', instagram_url: '', email_alias: '', name: '' }

export function SettingsPage() {
  const load = useCallback((signal: AbortSignal) => api.channels(signal), [])
  const { state, reload } = useRequest(load)

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-10">
      <AddChannelForm onAdded={reload} />
      <section aria-labelledby="channels-title" className="flex flex-col gap-4">
        <h2 id="channels-title" className="text-lg font-semibold">
          Your channels
        </h2>
        {state.status === 'loading' && <ChannelsSkeleton />}
        {state.status === 'error' && <LoadError onRetry={reload} />}
        {state.status === 'success' && state.data.length === 0 && (
          <p className="text-muted-foreground">No channel yet. The first one you add appears here.</p>
        )}
        {state.status === 'success' && state.data.length > 0 && (
          <ul className="flex flex-col">
            {state.data.map((channel) => (
              <ChannelRow key={channel.id} channel={channel} />
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function AddChannelForm({ onAdded }: { onAdded: () => void }) {
  const [form, setForm] = useState<NewChannel>(EMPTY_FORM)
  const [error, setError] = useState<ApiError | null>(null)
  const [saving, setSaving] = useState(false)
  const [added, setAdded] = useState<string | null>(null)
  const formRef = useRef<HTMLFormElement>(null)

  const update = (field: keyof NewChannel) => (value: string) => setForm((current) => ({ ...current, [field]: value }))
  const fieldError = (field: keyof NewChannel) => (error?.field === field ? error.message : undefined)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    setAdded(null)
    try {
      const channel = await api.createChannel(form)
      setForm(EMPTY_FORM)
      setAdded(channel.name)
      onAdded()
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
    <section aria-labelledby="add-channel-title" className="rounded-lg border border-border bg-card">
      <div className="flex flex-col gap-2 p-6 pb-0 sm:p-8 sm:pb-0">
        <h2 id="add-channel-title" className="text-lg font-semibold">
          Add a channel
        </h2>
        <p className="max-w-[60ch] text-pretty text-muted-foreground">
          Paste the links of the accounts you publish under. ViewFlare reads the name, avatar, banner
          and description from YouTube. TikTok and Instagram links are kept and shown until those
          platforms are connected.
        </p>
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
          <p role="status" className="text-sm text-muted-foreground">
            {added ? `${added} added.` : ''}
          </p>
        </div>
      </form>
    </section>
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

function ChannelRow({ channel }: { channel: Channel }) {
  return (
    <li className="flex gap-4 border-t border-border py-4 last:border-b">
      {channel.avatar_url ? (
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
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h3 className="truncate text-lg leading-tight font-semibold">{channel.name}</h3>
        {channel.email_alias && <p className="text-sm text-muted-foreground">{channel.email_alias}</p>}
        {channel.description && (
          <p className="line-clamp-2 max-w-[60ch] text-sm text-muted-foreground">{channel.description}</p>
        )}
        <ul className="mt-1 flex flex-col gap-1">
          {channel.accounts.map((account) => (
            <AccountLine key={`${account.platform}-${account.platform_id ?? account.handle}`} account={account} />
          ))}
        </ul>
      </div>
    </li>
  )
}

function AccountLine({ account }: { account: Account }) {
  const label = account.handle ?? account.platform_id ?? account.url
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 text-sm">
      <span className="w-20 shrink-0 font-medium">{PLATFORM_LABELS[account.platform]}</span>
      {account.url ? (
        <a href={account.url} target="_blank" rel="noreferrer" className="underline-offset-4 hover:underline">
          {label}
        </a>
      ) : (
        <span>{label}</span>
      )}
      {account.platform_id === null && <span className="text-muted-foreground">· Not connected yet</span>}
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
