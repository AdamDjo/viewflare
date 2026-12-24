import { useState, type FormEvent } from 'react'
import { ExternalLink, KeyRound, LoaderCircle, Unplug } from 'lucide-react'

import { Field } from '@/components/field'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import { api, type Account, type Channel } from '@/lib/api'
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
      <DropdownMenuItem onSelect={onConnect}>
        <KeyRound aria-hidden="true" />
        {connected.length > 0 ? 'Reconnect Instagram' : 'Connect Instagram'}
      </DropdownMenuItem>
      {connected.map((account) => (
        <DropdownMenuItem
          key={account.id}
          onSelect={() => act(() => api.disconnectInstagram(account.id), `Instagram disconnected from ${channel.name}.`)}
        >
          <Unplug aria-hidden="true" />
          Disconnect Instagram{connected.length > 1 && ` ${account.handle}`}
        </DropdownMenuItem>
      ))}
    </>
  )
}

/** Paste the token generated in the user's own Meta app. */
export function InstagramDialog({ channel, act, onClose }: { channel: Channel; act: Act; onClose: () => void }) {
  const [token, setToken] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await api.connectInstagram(channel.id, token.trim())
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught))
      setSaving(false)
      return
    }
    await act(() => Promise.resolve(), `Instagram connected to ${channel.name}.`)
    onClose()
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader
          title="Connect Instagram"
          help="In your Meta app: Use cases > Customize > API setup with Unified login > Generate token."
        />
        <DialogBody asChild>
          <form onSubmit={submit} noValidate>
            <Field
              name="instagram_token"
              type="password"
              label="Access token"
              value={token}
              onChange={setToken}
              error={error ?? undefined}
            />
            <a href={HELP_URL} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-sm underline">
              All the steps
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </a>
            <DialogFooter>
              <Button type="submit" disabled={saving || !token.trim()}>
                {saving && <LoaderCircle className="animate-spin" aria-hidden="true" />}
                Connect
              </Button>
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

/** The quiet line after an Instagram account: connected, posts, last refresh, or what is wrong. */
export function InstagramStatus({ account }: { account: Account }) {
  const state = account.instagram
  if (!state) return <span className="text-muted-foreground">· Not connected</span>
  const posts = `${state.posts} ${state.posts === 1 ? 'post' : 'posts'}`
  return (
    <span className="text-muted-foreground">
      {state.needs_reconnect ? (
        <span className="text-destructive">· Reconnect Instagram</span>
      ) : state.paused ? (
        `· Connected · ${posts} · updates off`
      ) : !state.synced_at && !state.error ? (
        '· Connected · first refresh running'
      ) : (
        <>
          · Connected · {posts}
          {state.synced_at && ` · ${ago(state.synced_at)}`}
          {state.error && <span className="text-destructive"> · {state.error}</span>}
        </>
      )}
    </span>
  )
}
