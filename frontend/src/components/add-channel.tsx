import { useCallback, useState, type FormEvent, type RefObject } from 'react'
import { ArrowLeft, Camera, Check, KeyRound, LoaderCircle, Music2, Plus, SquarePlay, type LucideIcon } from 'lucide-react'

import { ErrorLine } from '@/components/connections'
import { Field } from '@/components/field'
import { InstagramForm, INSTAGRAM_HELP } from '@/components/instagram'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { api, toApiError, type ApiError, type Channel, type Platform } from '@/lib/api'
import { PLATFORM_LABELS } from '@/lib/format'
import { canAddNetwork, hasYouTube, instagramConnected, useNetworkOn } from '@/lib/networks'
import { useIsGuest } from '@/lib/session'
import { announceChannelsChanged, openSetupAssistant } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'
import { useReturnFocus } from '@/lib/use-return-focus'

type Step = 'choose' | 'youtube' | 'instagram' | 'done'

const NETWORKS: { id: Platform; icon: LucideIcon; words: string }[] = [
  { id: 'youtube', icon: SquarePlay, words: 'Google sign-in or a link' },
  { id: 'instagram', icon: Camera, words: 'A token from your Meta app' },
  { id: 'tiktok', icon: Music2, words: 'Coming soon' },
]

/**
 * Add a channel, or a network to an existing one: pick the network, connect it its own way,
 * then name the channel. `channel` adds to that channel; `addedId` is the channel Google just
 * sent the browser back with.
 */
export function ChannelDialog({
  channel: existing,
  addedId,
  startWithYouTube,
  onNextChannel,
  returnTo,
  onClose,
}: {
  channel?: Channel
  addedId?: number
  startWithYouTube?: boolean
  onNextChannel?: (channel: Channel) => void
  /** Where focus goes on close, when the control that opened the dialog is gone by then. */
  returnTo?: RefObject<HTMLButtonElement | null>
  /** The channel added or changed, if any. */
  onClose: (changed?: Channel) => void
}) {
  const restoreFocus = useReturnFocus(returnTo)
  const on = useNetworkOn()
  const [channel, setChannel] = useState<Channel | undefined>(existing)
  const first: Step = addedId !== undefined ? 'done' : startWithYouTube ? 'youtube' : 'choose'
  const [step, setStep] = useState<Step>(first)
  // Radix focuses the first step itself. Only a later step takes focus: `autoFocus` on the
  // first one would hide from Radix where to send focus back to.
  const [moved, setMoved] = useState(false)
  if (!moved && step !== first) setMoved(true)
  const [added, setAdded] = useState<Platform>('youtube')
  const [changed, setChanged] = useState(false)
  const load = useCallback(
    async (signal: AbortSignal) => {
      if (addedId === undefined) return undefined
      return (await api.channels(signal, true)).find((item) => item.id === addedId)
    },
    [addedId],
  )
  const { state } = useRequest(load)
  const returned = state.status === 'success' ? state.data : undefined
  const current = channel ?? returned

  function connected(network: Platform, next: Channel) {
    setChannel(next)
    setAdded(network)
    setChanged(true)
    setStep('done')
    announceChannelsChanged()
  }

  const close = () => onClose(changed || addedId !== undefined ? current : undefined)
  const title = existing ? 'Add a network' : 'Add a channel'

  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent onCloseAutoFocus={restoreFocus}>
        {step === 'choose' && (
          <>
            <DialogHeader title={title} />
            <DialogBody>
              <ul className="grid auto-cols-fr gap-3 sm:grid-flow-col">
                {NETWORKS.filter((network) => on(network.id)).map((network, index) => (
                  <NetworkChoice
                    key={network.id}
                    {...network}
                    taken={taken(current, network.id)}
                    autoFocus={moved && index === 0}
                    onPick={() => setStep(network.id === 'youtube' ? 'youtube' : 'instagram')}
                  />
                ))}
              </ul>
            </DialogBody>
          </>
        )}
        {step === 'youtube' && (
          <YouTubeStep autoFocus={moved} channel={current} onBack={() => setStep('choose')} onConnected={(next) => connected('youtube', next)} onSetup={close} />
        )}
        {step === 'instagram' && (
          <>
            <DialogHeader title="Instagram" help={INSTAGRAM_HELP} />
            <InstagramForm
              autoFocus={moved}
              channelId={current?.id}
              onBack={() => setStep('choose')}
              onConnected={(next) => connected('instagram', next)}
            />
          </>
        )}
        {step === 'done' &&
          (current ? (
            <DoneStep
              key={current.id}
              autoFocus={moved}
              channel={current}
              network={added}
              onNextChannel={addedId ? onNextChannel : undefined}
              onDone={(next) => onClose(next)}
              onAnother={(next) => {
                setChannel(next)
                setChanged(true)
                setStep('choose')
              }}
            />
          ) : (
            <DialogHeader title={title} help={state.status === 'loading' ? 'Loading…' : "Can't load this channel."} />
          ))}
      </DialogContent>
    </Dialog>
  )
}

/** Why a network can't be picked for this channel, or nothing. */
function taken(channel: Channel | undefined, network: Platform): string | undefined {
  if (network === 'tiktok') return 'Coming soon'
  if (!channel) return undefined
  if (network === 'youtube') return hasYouTube(channel) ? 'Added' : undefined
  return instagramConnected(channel) ? 'Connected' : undefined
}

function NetworkChoice({
  id,
  icon: Icon,
  words,
  taken,
  autoFocus,
  onPick,
}: {
  id: Platform
  icon: LucideIcon
  words: string
  taken?: string
  autoFocus: boolean
  onPick: () => void
}) {
  return (
    <li className="flex">
      <button
        type="button"
        disabled={taken !== undefined}
        autoFocus={autoFocus && taken === undefined}
        onClick={onPick}
        className="flex w-full items-center gap-3 rounded-lg border-2 border-foreground p-4 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring disabled:border-border disabled:text-muted-foreground disabled:hover:bg-transparent sm:flex-col sm:text-center"
      >
        <Icon className="size-6 shrink-0" aria-hidden="true" />
        <span className="flex flex-col">
          <span className="font-semibold">{PLATFORM_LABELS[id]}</span>
          <span className="text-sm text-muted-foreground">{taken ?? words}</span>
        </span>
      </button>
    </li>
  )
}

export function BackButton({ onClick }: { onClick: () => void }) {
  return (
    <Button type="button" variant="ghost" onClick={onClick}>
      <ArrowLeft aria-hidden="true" />
      Back
    </Button>
  )
}

function YouTubeStep({
  autoFocus,
  channel,
  onBack,
  onConnected,
  onSetup,
}: {
  autoFocus: boolean
  channel: Channel | undefined
  onBack: () => void
  onConnected: (channel: Channel) => void
  /** Keys are missing: close, and let the setup assistant take over. */
  onSetup: () => void
}) {
  const [link, setLink] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState<'google' | 'link' | null>(null)

  async function run(kind: 'google' | 'link', action: () => Promise<void>) {
    setBusy(kind)
    setError(null)
    try {
      const connections = await api.connections()
      // A guest cannot set keys up: the request below says what is missing.
      if (connections.server && connections[kind === 'google' ? 'google' : 'youtube'].state === 'not_set_up') {
        onSetup()
        openSetupAssistant()
        return
      }
      await action()
    } catch (caught) {
      setError(toApiError(caught))
      setBusy(null)
    }
  }

  const google = () =>
    run('google', async () => {
      const { url } = channel ? await api.connectGoogle(channel.id) : await api.connectGoogleNew()
      window.location.assign(url)
    })

  function submit(event: FormEvent) {
    event.preventDefault()
    void run('link', async () => {
      const next = channel
        ? await api.addYouTube(channel.id, link.trim())
        : await api.createChannel({ name: '', email_alias: '', youtube_url: link.trim(), tiktok_url: '', instagram_url: '' })
      onConnected(next)
    })
  }

  return (
    <>
      <DialogHeader title="YouTube" help="Choose a channel in Google for Studio stats. A Brand Account may use a different name. A link gives public stats only." />
      <DialogBody>
        <Button size="lg" autoFocus={autoFocus} className="self-start" onClick={() => void google()} disabled={busy !== null}>
          {busy === 'google' ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <KeyRound aria-hidden="true" />}
          Connect with Google
        </Button>
        <form onSubmit={submit} noValidate className="flex flex-col gap-5 border-t border-border pt-5">
          <Field
            name="youtube_url"
            label="Or paste a link"
            placeholder="https://www.youtube.com/@yourchannel"
            value={link}
            onChange={setLink}
            error={error?.field === 'youtube_url' ? error.message : undefined}
          />
          <ErrorLine message={error && error.field !== 'youtube_url' ? error.message : null} />
          <DialogFooter>
            <Button type="submit" variant="outline" disabled={busy !== null || !link.trim()}>
              {busy === 'link' ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Plus aria-hidden="true" />}
              Add link
            </Button>
            <BackButton onClick={onBack} />
          </DialogFooter>
        </form>
      </DialogBody>
    </>
  )
}

/** The network is in: name the channel, give its contact email if wanted. */
function DoneStep({
  autoFocus,
  channel,
  network,
  onDone,
  onNextChannel,
  onAnother,
}: {
  autoFocus: boolean
  channel: Channel
  network: Platform
  onDone: (channel: Channel) => void
  onNextChannel?: (channel: Channel) => void
  onAnother: (channel: Channel) => void
}) {
  const on = useNetworkOn()
  // Emails are read from the server's mailbox, which is the owner's.
  const guest = useIsGuest()
  const suggested = guest || channel.email_alias ? null : channel.email_suggestion
  const [name, setName] = useState(channel.name)
  const [email, setEmail] = useState(channel.email_alias ?? suggested ?? '')
  const [error, setError] = useState<ApiError | null>(null)
  const [saving, setSaving] = useState(false)
  const account = channel.accounts.find((item) => item.platform === network && !item.archived_at)
  const more = canAddNetwork(channel, on)

  async function save(then: (channel: Channel) => void) {
    const update = {
      ...(name.trim() !== channel.name && { name: name.trim() }),
      ...(email.trim() !== (channel.email_alias ?? '') && { email_alias: email.trim() }),
    }
    setSaving(true)
    setError(null)
    try {
      let next = channel
      if (Object.keys(update).length > 0) {
        next = await api.updateChannel(channel.id, update)
        announceChannelsChanged()
      }
      then(next)
    } catch (caught) {
      setError(toApiError(caught))
      setSaving(false)
    }
  }

  return (
    <>
      <DialogHeader
        title={`${PLATFORM_LABELS[network]} added`}
        help={account?.handle ?? undefined}
      />
      <DialogBody asChild>
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault()
            void save(onDone)
          }}
        >
          <Field
            name="name"
            label="Channel name"
            type="text"
            value={name}
            onChange={setName}
            error={error?.field === 'name' ? error.message : undefined}
          />
          {!guest && (
            <Field
              name="email_alias"
              label="Contact email (optional)"
              type="email"
              placeholder="channel@example.com"
              hint={suggested ? 'Found in the channel description.' : undefined}
              value={email}
              onChange={setEmail}
              error={error?.field === 'email_alias' ? error.message : undefined}
            />
          )}
          <ErrorLine message={error && error.field !== 'name' && error.field !== 'email_alias' ? error.message : null} />
          <DialogFooter className="flex-wrap">
            <Button type="submit" autoFocus={autoFocus} disabled={saving}>
              {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
              Done
            </Button>
            {network === 'youtube' && onNextChannel && (
              <Button type="button" variant="outline" disabled={saving} onClick={() => void save(onNextChannel)}>
                Add another channel
              </Button>
            )}
            {more && (
              <Button type="button" variant="outline" disabled={saving} onClick={() => void save(onAnother)}>
                <Plus aria-hidden="true" />
                Add another network
              </Button>
            )}
          </DialogFooter>
        </form>
      </DialogBody>
    </>
  )
}
