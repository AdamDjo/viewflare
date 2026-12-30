import { useCallback, useContext, useState } from 'react'
import { Copy, LoaderCircle, MoreHorizontal, Plus, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { api, toApiError, type Invitation } from '@/lib/api'
import { SignedInUser } from '@/lib/session'
import { useRequest } from '@/lib/use-request'

const day = (moment: string) => new Date(moment).toLocaleDateString('en', { day: 'numeric', month: 'short' })

/** Settings > People, for the owner in accounts mode: who is invited. */
export function People({ say }: { say: (text: string) => void }) {
  if (!useContext(SignedInUser)?.is_owner) return null
  return <Invitations say={say} />
}

function Invitations({ say }: { say: (text: string) => void }) {
  const { state, reload, refresh } = useRequest(useCallback((signal: AbortSignal) => api.invitations(signal), []))
  const [creating, setCreating] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  async function revoke(id: number) {
    setFailure(null)
    try {
      await api.revokeInvitation(id)
      say('Invitation revoked.')
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
    refresh()
  }

  return (
    <section aria-labelledby="people-heading" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="people-heading" className="font-heading text-2xl leading-none font-extrabold uppercase">
          People
        </h2>
        {state.status === 'success' && state.data.enabled && (
          <Button variant="outline" onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" />
            Invite someone
          </Button>
        )}
      </div>
      {state.status === 'error' && (
        <p role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          Can't load the invitations.
          <Button variant="outline" size="sm" onClick={reload}>
            Try again
          </Button>
        </p>
      )}
      {state.status === 'success' && !state.data.enabled && (
        <p className="text-sm text-muted-foreground">Invitations open once each person's data is kept apart.</p>
      )}
      {state.status === 'success' && state.data.enabled && state.data.invitations.length === 0 && (
        <p className="text-sm text-muted-foreground">No open invitation.</p>
      )}
      {state.status === 'success' && state.data.invitations.length > 0 && (
        <ul aria-label="Open invitations" className="frame flex flex-col divide-y divide-border px-4">
          {state.data.invitations.map((invitation) => (
            <InvitationRow key={invitation.id} invitation={invitation} onRevoke={() => void revoke(invitation.id)} />
          ))}
        </ul>
      )}
      {failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      {creating && (
        <InviteDialog
          say={say}
          onClose={() => {
            setCreating(false)
            refresh()
          }}
        />
      )}
    </section>
  )
}

function InvitationRow({ invitation, onRevoke }: { invitation: Invitation; onRevoke: () => void }) {
  const label = `Invitation of ${day(invitation.created_at)}`
  return (
    <li className="flex min-h-12 items-center gap-3 py-2">
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="font-medium">{label}</span>
        <span className="text-sm text-muted-foreground">Expires {day(invitation.expires_at)}</span>
      </span>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon">
            <MoreHorizontal aria-hidden="true" />
            <span className="sr-only">Actions for the {label.toLowerCase()}</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={onRevoke}>
            <Trash2 aria-hidden="true" />
            Revoke
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  )
}

function InviteDialog({ say, onClose }: { say: (text: string) => void; onClose: () => void }) {
  const [link, setLink] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  async function create() {
    setBusy(true)
    setFailure(null)
    try {
      setLink((await api.createInvitation()).link)
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
    setBusy(false)
  }

  async function copy(text: string) {
    setFailure(null)
    try {
      await navigator.clipboard.writeText(text)
      say('Link copied.')
      onClose()
    } catch {
      setFailure('Could not copy. Select the link and copy it by hand.')
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader
          title="Invite someone"
          help={link ? 'Copy the link now: it is not shown again.' : 'One link, for one person, for 7 days.'}
        />
        <DialogBody>
          {link && (
            <Input aria-label="Invitation link" readOnly value={link} onFocus={(event) => event.target.select()} />
          )}
          {failure && (
            <p role="alert" className="text-sm text-destructive">
              {failure}
            </p>
          )}
          <DialogFooter>
            {link ? (
              <Button key="copy" autoFocus onClick={() => void copy(link)}>
                <Copy aria-hidden="true" />
                Copy link
              </Button>
            ) : (
              <Button key="create" onClick={() => void create()} disabled={busy}>
                {busy ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Plus aria-hidden="true" />}
                Create link
              </Button>
            )}
            <Button variant="ghost" onClick={onClose}>
              Close
            </Button>
          </DialogFooter>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}
