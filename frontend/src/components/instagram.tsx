import { useState, type FormEvent, type RefObject } from 'react'
import { ExternalLink, KeyRound, LoaderCircle, Unplug } from 'lucide-react'

import { ErrorLine } from '@/components/connections'
import { Field } from '@/components/field'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import { api, type Account, type Channel, type InstagramChoice } from '@/lib/api'
import { announceChannelsChanged } from '@/lib/setup-events'
import { useReturnFocus } from '@/lib/use-return-focus'
import type { Act } from '@/lib/use-channel-actions'

const HELP_URL = 'https://github.com/AdamDjo/viewflare#connect-instagram'
const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' })

function ago(iso: string) {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60_000)
  if (Math.abs(minutes) < 60) return relative.format(minutes, 'minute')
  if (Math.abs(minutes) < 48 * 60) return relative.format(Math.round(minutes / 60), 'hour')
  return relative.format(Math.round(minutes / 1440), 'day')
}

/** Connect, reconnect or disconnect Instagram, in a channel's menu. */
export function InstagramMenuItems({ channel, act, onConnect }: { channel: Channel; act: Act; onConnect: () => void }) {
  const accounts = channel.accounts.filter((a) => a.platform === 'instagram' && !a.archived_at)
  const connected = accounts.filter((a) => a.instagram)
  return (
    <>
      {accounts.length > 0 && (
        <DropdownMenuItem onSelect={onConnect}>
          <KeyRound aria-hidden="true" />
          {connected.length > 0 ? 'Reconnect Instagram' : 'Connect Instagram'}
        </DropdownMenuItem>
      )}
      {connected.map((account) => (
        <DropdownMenuItem
          key={account.id}
          onSelect={() => act(() => api.disconnectInstagram(account.id), `Instagram disconnected from ${channel.name}. Private figures erased.`)}
        >
          <Unplug aria-hidden="true" />
          Disconnect Instagram{connected.length > 1 && ` ${account.handle}`}
        </DropdownMenuItem>
      ))}
    </>
  )
}

export const INSTAGRAM_HELP = 'In your Meta app: Use cases > Customize > API setup with Unified login > Generate token.'

/** Paste the token generated in the user's own Meta app. Without a channel, one is created. */
export function InstagramForm({
  autoFocus,
  channelId,
  onBack,
  onConnected,
}: {
  autoFocus?: boolean
  channelId?: number
  /** "Back" in the add dialog; without it the button cancels. */
  onBack: () => void
  onConnected: (channel: Channel) => void
}) {
  const [token, setToken] = useState('')
  const [choices, setChoices] = useState<InstagramChoice[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  async function connect(userId?: string) {
    setSaving(true)
    setError(null)
    try {
      const result = await api.connectInstagram(channelId, token.trim(), userId)
      if (result.connected) return onConnected(result.channel)
      setChoices(result.choose)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught))
    }
    setSaving(false)
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void connect()
  }

  return (
    <DialogBody asChild>
      <form onSubmit={submit} noValidate>
        {choices ? (
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-sm font-medium">This token covers several accounts. Which one?</legend>
            {choices.map((choice, index) => (
              <Button
                key={choice.user_id}
                type="button"
                variant="outline"
                size="lg"
                className="justify-between"
                autoFocus={index === choices.findIndex((item) => !item.channel)}
                disabled={saving || choice.channel !== null}
                onClick={() => void connect(choice.user_id)}
              >
                @{choice.username}
                {choice.channel && <span className="font-normal text-muted-foreground">On {choice.channel}</span>}
              </Button>
            ))}
            <ErrorLine message={error} />
          </fieldset>
        ) : (
          <>
            <Field
              name="instagram_token"
              type="password"
              label="Access token"
              autoFocus={autoFocus}
              value={token}
              onChange={setToken}
              error={error ?? undefined}
            />
            <a href={HELP_URL} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 self-start text-sm underline">
              All the steps
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </a>
          </>
        )}
        <DialogFooter>
          {!choices && (
            <Button type="submit" disabled={saving || !token.trim()}>
              {saving && <LoaderCircle className="animate-spin" aria-hidden="true" />}
              Connect
            </Button>
          )}
          <Button type="button" variant="outline" onClick={choices ? () => setChoices(null) : onBack}>
            {choices || channelId === undefined ? 'Back' : 'Cancel'}
          </Button>
        </DialogFooter>
      </form>
    </DialogBody>
  )
}

/** Connect or reconnect the Instagram account of a channel. */
export function InstagramDialog({
  channel,
  returnTo,
  onClose,
}: {
  channel: Channel
  returnTo?: RefObject<HTMLButtonElement | null>
  onClose: () => void
}) {
  const restoreFocus = useReturnFocus(returnTo)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent onCloseAutoFocus={restoreFocus}>
        <DialogHeader title="Connect Instagram" help={INSTAGRAM_HELP} />
        <InstagramForm
          channelId={channel.id}
          onBack={onClose}
          onConnected={() => {
            announceChannelsChanged()
            onClose()
          }}
        />
      </DialogContent>
    </Dialog>
  )
}

/** The quiet line after an Instagram account: connected, posts, last refresh, or what is wrong. */
export function InstagramStatus({ account }: { account: Account }) {
  const state = account.instagram
  // On a phone the state takes its own line, where a leading dot reads as a stray mark.
  const dot = <span className="max-sm:hidden">· </span>
  if (!state) return <span className="text-muted-foreground">{dot}Not connected</span>
  const posts = `${state.posts} ${state.posts === 1 ? 'post' : 'posts'}`
  return (
    <span className="text-muted-foreground">
      {dot}
      {state.paused ? (
        `Connected · ${posts} · updates off`
      ) : !state.synced_at && !state.error ? (
        'Connected · first refresh running'
      ) : (
        <>
          Connected · {posts}
          {state.synced_at && ` · ${ago(state.synced_at)}`}
          {state.error && <span className="text-destructive"> · {state.error}</span>}
        </>
      )}
    </span>
  )
}
