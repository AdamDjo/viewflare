import { useCallback, useEffect, useId, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { Check, Copy, Ellipsis, ExternalLink, FileJson, LoaderCircle, Pencil, Send, Trash2, TriangleAlert } from 'lucide-react'

import { DiscordDialog } from '@/components/discord-connection'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, ApiError, toApiError, type ConnectionSource, type Connections, type ConnectionState } from '@/lib/api'
import { ClientPicture } from '@/components/setup-pictures'
import { useNetworkOn } from '@/lib/networks'
import { announceConnectionsChanged, onSetupSignal, openSetupAssistant } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { cn } from '@/lib/utils'

/** The mail server for an address, guessed from its domain (the API makes the same guess). */
const IMAP_HOSTS: Record<string, string> = {
  'gmail.com': 'imap.gmail.com',
  'googlemail.com': 'imap.gmail.com',
  'outlook.com': 'outlook.office365.com',
  'hotmail.com': 'outlook.office365.com',
  'live.com': 'outlook.office365.com',
  'office365.com': 'outlook.office365.com',
  'yahoo.com': 'imap.mail.yahoo.com',
  'icloud.com': 'imap.mail.me.com',
  'me.com': 'imap.mail.me.com',
  'hostinger.com': 'imap.hostinger.com',
}

function guessImapHost(address: string): string {
  const domain = address.trim().toLowerCase().split('@').pop() ?? ''
  if (!address.includes('@') || !domain.includes('.')) return ''
  return IMAP_HOSTS[domain] ?? `imap.${domain}`
}

const STATE_LABELS: Record<ConnectionState, string> = {
  not_set_up: 'Not set up',
  ready: 'Ready',
  error: 'Error',
}

type Which = 'google' | 'mailbox' | 'youtube' | 'discord'

const REMOVED: Record<Which, string> = {
  google: 'Google client removed.',
  youtube: 'YouTube key removed.',
  mailbox: 'Mailbox removed.',
  discord: 'Discord removed. No more daily summary.',
}

/** Settings > Connections: a row per service. A guest only has their own Discord. */
export function ConnectionsSection({ notify }: { notify: (text: string) => void }) {
  const { state, refresh } = useRequest(useCallback((signal: AbortSignal) => api.connections(signal), []))
  // The setup assistant can change things too.
  useEffect(() => onSetupSignal('changed', refresh), [refresh])
  const [open, setOpen] = useState<Which | null>(null)
  // The YouTube key, Google and the assistant that sets them up are YouTube's.
  const youtube = useNetworkOn()('youtube')
  const [failure, setFailure] = useState<string | null>(null)

  const setup = state.status === 'success' && state.data.server && youtube ? state.data.setup : null
  const unfinished = setup && setup.done < setup.total

  async function forget(which: Which) {
    setFailure(null)
    try {
      const forgets = {
        google: api.forgetGoogle,
        youtube: api.forgetYouTubeKey,
        mailbox: api.forgetMailbox,
        discord: api.forgetDiscord,
      }
      await forgets[which]()
      notify(REMOVED[which])
      announceConnectionsChanged()
      refresh()
    } catch (caught) {
      setFailure(caught instanceof Error ? caught.message : String(caught))
    }
  }

  async function testDiscord() {
    setFailure(null)
    try {
      await api.testDiscord()
      notify('Test sent. Look in your Discord channel.')
    } catch (caught) {
      setFailure(caught instanceof Error ? caught.message : String(caught))
    }
  }

  return (
    <section aria-labelledby="connections-heading" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="connections-heading" tabIndex={-1} className="scroll-mt-20 font-heading text-2xl leading-none font-extrabold uppercase">
          Connections
        </h2>
        {setup && (
          <Button variant={unfinished ? 'default' : 'outline'} size="sm" onClick={openSetupAssistant}>
            {unfinished ? `${setup.done ? 'Continue setup' : 'Get started'} · ${setup.done}/${setup.total}` : 'Setup assistant'}
          </Button>
        )}
      </div>
      {failure && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {failure}
        </p>
      )}
      {state.status === 'loading' && <Skeleton className="h-24 w-full" />}
      {state.status === 'error' && (
        <p className="text-sm text-destructive">The connections could not be loaded.</p>
      )}
      {state.status === 'success' && (
        <>
          <ul className="frame flex flex-col divide-y divide-border px-4">
            {youtube && state.data.server && (
              <>
              <ConnectionRow
                name="YouTube key"
                detail="Public details and stats of your videos"
                info={state.data.youtube}
                onOpen={state.data.youtube.state === 'not_set_up' ? openSetupAssistant : () => setOpen('youtube')}
                onForget={() => forget('youtube')}
              />
              <ConnectionRow
                name="Google"
                detail="Studio metrics: click-through rate, watch time, subscribers"
                info={state.data.google}
                onOpen={state.data.google.state === 'not_set_up' ? openSetupAssistant : () => setOpen('google')}
                onForget={() => forget('google')}
              />
              </>
            )}
            {state.data.server && (
              <ConnectionRow
                name="Mailbox (optional)"
                detail={
                  state.data.mailbox.state === 'not_set_up'
                    ? 'Unread emails per channel'
                    : `${state.data.mailbox.user} on ${state.data.mailbox.host}`
                }
                info={state.data.mailbox}
                onOpen={() => setOpen('mailbox')}
                onForget={() => forget('mailbox')}
              />
            )}
            <ConnectionRow
              name="Discord (optional)"
              detail={
                state.data.discord.state === 'not_set_up'
                  ? 'Morning summary in your Discord server'
                  : `Summary every day at ${state.data.discord.time}`
              }
              info={state.data.discord}
              onOpen={() => setOpen('discord')}
              onForget={() => forget('discord')}
              onTest={state.data.discord.url_set ? () => void testDiscord() : undefined}
            />
          </ul>
          <Dialog open={open === 'youtube'} onOpenChange={(next) => !next && setOpen(null)}>
            <DialogContent>
              <DialogHeader title="YouTube key" help="Your own key: ViewFlare never shares one." />
              <YouTubeKeyForm
                data={state.data}
                onSaved={() => {
                  setOpen(null)
                  notify('YouTube key saved.')
                  refresh()
                  announceConnectionsChanged()
                }}
              />
            </DialogContent>
          </Dialog>
          <GoogleDialog
            key={`google-${open === 'google'}`}
            open={open === 'google'}
            data={state.data}
            onClose={() => setOpen(null)}
            onSaved={() => {
              setOpen(null)
              notify('Google is set up. Connect each channel from its "…" menu.')
              announceConnectionsChanged()
              refresh()
            }}
          />
          <MailboxDialog
            key={`mailbox-${open === 'mailbox'}`}
            open={open === 'mailbox'}
            data={state.data}
            onClose={() => setOpen(null)}
            onSaved={() => {
              setOpen(null)
              notify('Mailbox connected.')
              announceConnectionsChanged()
              refresh()
            }}
          />
          <DiscordDialog
            key={`discord-${open === 'discord'}`}
            open={open === 'discord'}
            data={state.data}
            notify={notify}
            onClose={() => setOpen(null)}
            onSaved={() => {
              setOpen(null)
              notify('Discord summary saved.')
              refresh()
            }}
          />
        </>
      )}
    </section>
  )
}

function ConnectionRow({
  name,
  detail,
  info,
  onOpen,
  onForget,
  onTest,
}: {
  name: string
  detail: string
  info: { state: ConnectionState; source: ConnectionSource; error: string | null }
  onOpen: () => void
  onForget: () => void
  /** A "Send a test" action, for connections that send something. */
  onTest?: () => void
}) {
  return (
    <li className="flex items-center gap-3 py-3">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-medium">{name}</span>
          <StateBadge state={info.state} />
          {info.source === 'env' && (
            <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
              set in .env
            </span>
          )}
        </p>
        <p className="text-sm break-words text-muted-foreground">{detail}</p>
        {info.error && <p className="text-sm text-destructive">{info.error}</p>}
      </div>
      {info.state === 'not_set_up' ? (
        <Button variant="outline" size="sm" onClick={onOpen}>Set up</Button>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" className="size-8" aria-label={`Actions for ${name}`}>
              <Ellipsis aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={onOpen}>
              <Pencil aria-hidden="true" />
              {info.source === 'env' ? 'Show' : 'Change'}
            </DropdownMenuItem>
            {onTest && (
              <DropdownMenuItem onSelect={onTest}>
                <Send aria-hidden="true" />
                Send a test
              </DropdownMenuItem>
            )}
            {info.source === 'app' && (
              <DropdownMenuItem onSelect={onForget}>
                <Trash2 aria-hidden="true" />
                Remove
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </li>
  )
}

function StateBadge({ state }: { state: ConnectionState }) {
  return (
    <span
      className={cn(
        'rounded-full px-2 py-0.5 text-xs font-medium',
        state === 'ready' && 'bg-primary/15 text-foreground',
        state === 'error' && 'bg-destructive/15 text-destructive',
        state === 'not_set_up' && 'border border-border text-muted-foreground',
      )}
    >
      {STATE_LABELS[state]}
    </span>
  )
}

export function TextField({
  label,
  hint,
  error,
  ...props
}: { label: string; hint?: string; error?: string } & React.ComponentProps<typeof Input>) {
  const id = useId()
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <Input id={id} className="h-9" aria-invalid={error ? true : undefined} spellCheck={false} {...props} />
      {error && <p className="text-sm text-destructive">{error}</p>}
      {hint && <p className="text-sm text-muted-foreground">{hint}</p>}
    </div>
  )
}

export function ErrorLine({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      {message}
    </p>
  )
}

const GOOGLE_LINKS = {
  branding: 'https://console.cloud.google.com/auth/branding',
  consent: 'https://console.cloud.google.com/auth/audience',
  clients: 'https://console.cloud.google.com/auth/clients',
} as const

export function ExternalLinkText({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 font-medium underline underline-offset-2"
    >
      {children}
      <ExternalLink className="size-3.5" aria-hidden="true" />
    </a>
  )
}

export function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Not allowed here: the address stays selectable in the box next to the button.
    }
  }
  return (
    <Button type="button" variant="outline" size="sm" onClick={copy}>
      {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      {copied ? 'Copied' : 'Copy'}
    </Button>
  )
}

const MAX_FILE_BYTES = 16 * 1024

export function GoogleSetup({ data, onSaved }: { data: Connections; onSaved: () => void }) {
  const [step, setStep] = useState(0)
  const google = data.google
  const readOnly = google.source === 'env'
  const [clientId, setClientId] = useState(google.client_id)
  const [secret, setSecret] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [saving, setSaving] = useState(false)
  const [dragging, setDragging] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  async function run(save: () => Promise<unknown>) {
    setSaving(true)
    setError(null)
    try {
      await save()
      onSaved()
    } catch (caught) {
      setError(toApiError(caught))
    } finally {
      setSaving(false)
    }
  }

  async function takeFile(file: File | undefined) {
    if (!file) return
    if (file.size > MAX_FILE_BYTES) {
      setError(new ApiError('This file is too big to be the one Google gave you.'))
      return
    }
    const text = await file.text()
    await run(() => api.saveGoogleFile(text))
  }

  function drop(event: DragEvent) {
    event.preventDefault()
    setDragging(false)
    void takeFile(event.dataTransfer.files[0])
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void run(() => api.saveGoogleClient(clientId, secret))
  }

  return (
    <div className="flex flex-col gap-5">
          {readOnly ? (
            <p className="text-sm">
              Google is set in the <code>.env</code> file (client ID {google.client_id}). Change it there, then
              restart ViewFlare.
            </p>
          ) : (
            <>
              <div className="flex flex-col gap-3 text-sm">
                <h3 className="font-semibold">
                  {step + 1} / 4 · {['Choose a project', 'Choose who can connect', 'Set the return address', 'Save your Google client'][step]}
                </h3>
                {step === 0 && (
                  <>
                    <p>Already have a Google web client? You can reuse it for all your channels.</p>
                    <Button className="self-start" onClick={() => setStep(2)}>Use an existing project</Button>
                    <p>For a new project, open <ExternalLinkText href={GOOGLE_LINKS.branding}>Google Auth Platform</ExternalLinkText>,
                      choose Get started and select External.</p>
                  </>
                )}
                {step === 1 && (
                  <p>Open <ExternalLinkText href={GOOGLE_LINKS.consent}>Audience</ExternalLinkText>.
                    In Testing, add each Google address under Test users, including your own.
                    A ViewFlare invitation alone won’t grant YouTube access.</p>
                )}
                {step === 2 && (
                  <>
                    <p>Open <ExternalLinkText href={GOOGLE_LINKS.clients}>Clients</ExternalLinkText> and select or create a Web application.
                      Add this address under <strong>Authorized redirect URIs</strong> and save. Keep existing addresses.</p>
                    <div className="flex items-center gap-2">
                      <code className="min-w-0 flex-1 break-all rounded-md border border-border bg-muted px-2 py-1.5 text-xs">
                        {google.redirect_uri}
                      </code>
                      <CopyButton text={google.redirect_uri} />
                    </div>
                    <details>
                      <summary className="cursor-pointer">Using a project in Testing?</summary>
                      <p className="mt-2">Add each Google address under <ExternalLinkText href={GOOGLE_LINKS.consent}>Audience</ExternalLinkText> → Test users before connecting.</p>
                    </details>
                    <details>
                      <summary className="cursor-pointer">Where do I paste it?</summary>
                      <div className="mt-2 max-w-sm"><ClientPicture redirectUri={google.redirect_uri} /></div>
                    </details>
                  </>
                )}
                {step === 3 && (
                  <p>Use the JSON downloaded when Google created your client secret.
                    If you lost it, open <ExternalLinkText href={GOOGLE_LINKS.clients}>Clients</ExternalLinkText>,
                    select your web client and choose Add secret if available. Download it immediately.</p>
                )}
                <div className="flex flex-wrap gap-2">
                  {step > 0 && <Button variant="outline" size="sm" onClick={() => setStep(step - 1)}>Back</Button>}
                  {step < 3 && (
                    <Button variant={step === 0 ? 'outline' : 'default'} size="sm" onClick={() => setStep(step + 1)}>
                      {step === 0 ? 'Continue with a new project' : 'Next'}
                    </Button>
                  )}
                </div>
              </div>
              {step === 3 && (
                <>
                  <label
                    htmlFor="google-file"
                    onDragOver={(event) => {
                      event.preventDefault()
                      setDragging(true)
                    }}
                    onDragLeave={() => setDragging(false)}
                    onDrop={drop}
                    className={cn(
                      'flex cursor-pointer flex-col items-center gap-1 rounded-md border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground',
                      'focus-within:ring-2 focus-within:ring-ring hover:bg-muted',
                      dragging && 'bg-muted',
                    )}
                  >
                    {saving ? (
                      <LoaderCircle className="size-5 animate-spin" aria-hidden="true" />
                    ) : (
                      <FileJson className="size-5" aria-hidden="true" />
                    )}
                    <span>Drop client_secret_….json here, or click to choose it</span>
                    <input
                      ref={fileRef}
                      id="google-file"
                      type="file"
                      accept=".json,application/json"
                      className="sr-only"
                      onChange={(event) => {
                        void takeFile(event.target.files?.[0])
                        event.target.value = ''
                      }}
                    />
                  </label>

                  <details className="text-sm" open={error?.field === 'client_id'}>
                    <summary className="cursor-pointer font-medium">Or paste the two values</summary>
                    <form onSubmit={submit} className="mt-3 flex flex-col gap-4" noValidate>
                      <TextField
                        label="Client ID"
                        name="client_id"
                        autoComplete="off"
                        value={clientId}
                        onChange={(event) => setClientId(event.target.value)}
                        error={error?.field === 'client_id' ? error.message : undefined}
                      />
                      <TextField
                        label="Client secret"
                        name="client_secret"
                        type="password"
                        autoComplete="off"
                        placeholder={google.secret_set ? 'Saved. Type a new one to replace it.' : undefined}
                        value={secret}
                        onChange={(event) => setSecret(event.target.value)}
                      />
                      <div>
                        <Button type="submit" disabled={saving || !clientId || !secret}>
                          Save
                        </Button>
                      </div>
                    </form>
                  </details>
                  <ErrorLine message={error && error.field !== 'client_id' ? error.message : null} />
                </>
              )}
            </>
          )}
    </div>
  )
}

function GoogleDialog({
  open,
  data,
  onClose,
  onSaved,
}: {
  open: boolean
  data: Connections
  onClose: () => void
  onSaved: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader
          title="Set up Google"
          help="ViewFlare reads your Studio metrics with your own Google project. Read-only."
        />
        <GoogleSetup data={data} onSaved={onSaved} />
      </DialogContent>
    </Dialog>
  )
}

function MailboxDialog({
  open,
  data,
  onClose,
  onSaved,
}: {
  open: boolean
  data: Connections
  onClose: () => void
  onSaved: () => void
}) {
  const mailbox = data.mailbox
  const readOnly = mailbox.source === 'env'
  const [user, setUser] = useState(mailbox.user)
  const [password, setPassword] = useState('')
  const [host, setHost] = useState(mailbox.host)
  const [hostEdited, setHostEdited] = useState(Boolean(mailbox.host))
  const [port, setPort] = useState(String(mailbox.port || 993))
  const [error, setError] = useState<ApiError | null>(null)
  const [testing, setTesting] = useState(false)
  const shownHost = hostEdited ? host : guessImapHost(user)
  const canKeepPassword = mailbox.stored_password

  async function submit(event: FormEvent) {
    event.preventDefault()
    setTesting(true)
    setError(null)
    try {
      await api.saveMailbox({ user, password, host: shownHost, port: Number(port) || 993 })
      onSaved()
    } catch (caught) {
      setError(toApiError(caught))
    } finally {
      setTesting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader
          title="Set up the mailbox"
          help="The mailbox that receives your channel addresses. ViewFlare only reads it and never marks an email as read."
        />
        {readOnly ? (
          <p className="text-sm">
            The mailbox ({mailbox.user} on {mailbox.host}) is set in the <code>.env</code> file. Change it there, then
            restart ViewFlare.
          </p>
        ) : (
          <DialogBody asChild>
            <form method="post" onSubmit={submit} noValidate>
              <TextField
                label="Email address"
                name="username"
                type="email"
                autoComplete="username"
                placeholder="you@example.com"
                value={user}
                onChange={(event) => setUser(event.target.value)}
                error={error?.field === 'user' ? error.message : undefined}
              />
              <TextField
                label="Password"
                name="password"
                type="password"
                autoComplete="current-password"
                placeholder={canKeepPassword ? 'Saved. Leave empty to keep it.' : undefined}
                hint="Gmail and Outlook need an app password."
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                error={error?.field === 'password' ? error.message : undefined}
              />
              <details className="text-sm" open={Boolean(error && !error.field && !shownHost)}>
                <summary className="cursor-pointer font-medium">Advanced</summary>
                <div className="mt-3 grid gap-4 sm:grid-cols-[1fr_6rem]">
                  <TextField
                    label="IMAP server"
                    name="imap_host"
                    autoComplete="off"
                    placeholder="imap.example.com"
                    value={shownHost}
                    onChange={(event) => {
                      setHost(event.target.value)
                      setHostEdited(true)
                    }}
                  />
                  <TextField
                    label="Port"
                    name="imap_port"
                    inputMode="numeric"
                    autoComplete="off"
                    value={port}
                    onChange={(event) => setPort(event.target.value)}
                  />
                </div>
              </details>
              <ErrorLine message={error && error.field !== 'user' && error.field !== 'password' ? error.message : null} />
              <DialogFooter>
                <Button type="submit" size="lg" disabled={testing || !user || (!password && !canKeepPassword)}>
                  {testing && <LoaderCircle className="animate-spin" aria-hidden="true" />}
                  {testing ? 'Testing…' : 'Test connection'}
                </Button>
                <p className="text-sm text-muted-foreground">Saved only if the test works.</p>
              </DialogFooter>
            </form>
          </DialogBody>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** Paste the YouTube key: tested at once with one cheap call, saved only if it works. */
export function YouTubeKeyForm({ data, onSaved }: { data: Connections; onSaved: () => void }) {
  const [key, setKey] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [testing, setTesting] = useState(false)

  if (data.youtube.source === 'env') {
    return (
      <p className="text-sm">
        The YouTube key is set in the <code>.env</code> file. Change it there, then restart ViewFlare.
      </p>
    )
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setTesting(true)
    setError(null)
    try {
      await api.saveYouTubeKey(key)
      setKey('')
      onSaved()
    } catch (caught) {
      setError(toApiError(caught))
    } finally {
      setTesting(false)
    }
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-3">
      <TextField
        label="YouTube key"
        name="youtube_key"
        type="password"
        autoComplete="off"
        placeholder={data.youtube.key_set ? 'Saved. Paste a new one to replace it.' : 'AIza…'}
        value={key}
        onChange={(event) => setKey(event.target.value)}
        error={error?.message}
      />
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={testing || !key.trim()}>
          {testing && <LoaderCircle className="animate-spin" aria-hidden="true" />}
          {testing ? 'Testing…' : 'Test and save'}
        </Button>
        <p className="text-sm text-muted-foreground">One test call, saved only if it works.</p>
      </div>
    </form>
  )
}
