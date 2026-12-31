import { useCallback, useContext, useState, type ReactNode } from 'react'
import { Copy, Gauge, LoaderCircle, MoreHorizontal, Plus, Trash2 } from 'lucide-react'

import { LimitsDialog } from '@/components/limits-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { api, toApiError, type Invitation, type Person } from '@/lib/api'
import { SignedInUser } from '@/lib/session'
import { useRequest } from '@/lib/use-request'
import { useReturnFocus } from '@/lib/use-return-focus'

const day = (moment: string) => new Date(moment).toLocaleDateString('en', { day: 'numeric', month: 'short' })

/** Settings > People, for the owner in accounts mode: who has access, and who is invited. */
export function People({ say }: { say: (text: string) => void }) {
  if (!useContext(SignedInUser)?.is_owner) return null
  return <Invitations say={say} />
}

function Invitations({ say }: { say: (text: string) => void }) {
  const { state, reload, refresh } = useRequest(useCallback((signal: AbortSignal) => api.invitations(signal), []))
  const [creating, setCreating] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const people = useRequest(useCallback((signal: AbortSignal) => api.people(signal), []))

  const [removing, setRemoving] = useState<Person | null>(null)
  // Whose limits are being changed: one person's, or everybody's.
  const [limiting, setLimiting] = useState<Person | 'default' | null>(null)
  const defaults = people.state.status === 'success' ? people.state.data.defaults : null

  async function remove(id: number) {
    setRemoving(null)
    setFailure(null)
    try {
      await api.removePerson(id)
      say('Access removed.')
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
    people.refresh()
  }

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
        <div className="flex flex-wrap items-center gap-2">
          {defaults && (
            <Button variant="outline" onClick={() => setLimiting('default')}>
              <Gauge aria-hidden="true" />
              Guest limits
            </Button>
          )}
          {state.status === 'success' && (
            <Button variant="outline" onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Invite someone
            </Button>
          )}
        </div>
      </div>
      {people.state.status === 'error' && (
        <p role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          Can't load the people.
          <Button variant="outline" size="sm" onClick={people.reload}>
            Try again
          </Button>
        </p>
      )}
      {people.state.status === 'success' && people.state.data.people.length > 0 && (
        <ul aria-label="People with access" className="frame flex flex-col divide-y divide-border px-4">
          {people.state.data.people.map((person) => (
            <PersonRow
              key={person.id}
              person={person}
              onLimits={() => setLimiting(person)}
              onRemove={() => setRemoving(person)}
            />
          ))}
        </ul>
      )}
      {state.status === 'error' && (
        <p role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          Can't load the invitations.
          <Button variant="outline" size="sm" onClick={reload}>
            Try again
          </Button>
        </p>
      )}
      {state.status === 'success' && state.data.invitations.length === 0 && (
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
      {limiting && defaults && (
        <LimitsDialog
          person={limiting === 'default' ? undefined : limiting}
          defaults={defaults}
          onClose={() => setLimiting(null)}
          onSaved={() => {
            setLimiting(null)
            say('Limits saved.')
            people.refresh()
          }}
        />
      )}
      {removing && (
        <RemoveDialog person={removing} onRemove={() => void remove(removing.id)} onClose={() => setRemoving(null)} />
      )}
      {creating && (
        <InviteDialog
          say={say}
          onClose={() => {
            setCreating(false)
            refresh()
            people.refresh()
          }}
        />
      )}
    </section>
  )
}

function PersonRow({ person, onLimits, onRemove }: { person: Person; onLimits: () => void; onRemove: () => void }) {
  const label = person.name ?? person.email
  if (person.erased_at) {
    return <Row title={label} detail={`Removed. Data erased on ${day(person.erased_at)}`} />
  }
  const own = person.channels !== null || person.units !== null
  const detail = person.name ? person.email : 'Has access'
  return (
    <Row title={label} detail={own ? `${detail} · Own limits` : detail} menu={`Actions for ${label}`}>
      <DropdownMenuItem onSelect={onLimits}>
        <Gauge aria-hidden="true" />
        Limits
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={onRemove}>
        <Trash2 aria-hidden="true" />
        Remove access
      </DropdownMenuItem>
    </Row>
  )
}

function RemoveDialog({ person, onRemove, onClose }: { person: Person; onRemove: () => void; onClose: () => void }) {
  // The day the server will erase their data: 7 days from the removal.
  const [erased] = useState(() => day(new Date(Date.now() + 7 * 24 * 60 * 60 * 1000).toISOString()))
  const restoreFocus = useReturnFocus()
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent onCloseAutoFocus={restoreFocus}>
        <DialogHeader title={`Remove ${person.name ?? person.email}?`} help={`Their data is erased on ${erased}.`} />
        <DialogBody>
          <p className="text-sm">A new invitation used before then keeps it.</p>
          <DialogFooter>
            <Button variant="destructive" onClick={onRemove}>
              <Trash2 aria-hidden="true" />
              Remove access
            </Button>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
          </DialogFooter>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

function InvitationRow({ invitation, onRevoke }: { invitation: Invitation; onRevoke: () => void }) {
  const label = `Invitation of ${day(invitation.created_at)}`
  return (
    <Row title={label} detail={`Expires ${day(invitation.expires_at)}`} menu={`Actions for the ${label.toLowerCase()}`}>
      <DropdownMenuItem onSelect={onRevoke}>
        <Trash2 aria-hidden="true" />
        Revoke
      </DropdownMenuItem>
    </Row>
  )
}

function Row({ title, detail, menu, children }: { title: string; detail: string; menu?: string; children?: ReactNode }) {
  return (
    <li className="flex min-h-12 items-center gap-3 py-2">
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate font-medium">{title}</span>
        <span className="truncate text-sm text-muted-foreground">{detail}</span>
      </span>
      {menu && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon">
              <MoreHorizontal aria-hidden="true" />
              <span className="sr-only">{menu}</span>
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">{children}</DropdownMenuContent>
        </DropdownMenu>
      )}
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
