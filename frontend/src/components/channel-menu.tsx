import { useId, useRef, useState, type FormEvent } from 'react'
import { Archive, ArchiveRestore, ArrowRightLeft, Check, CircleDollarSign, Ellipsis, KeyRound, LoaderCircle, Mail, Pencil, Plus, Unplug } from 'lucide-react'

import { ChannelDialog } from '@/components/add-channel'
import { Field } from '@/components/field'
import { InstagramDialog, InstagramMenuItems } from '@/components/instagram'
import { RpmDialog } from '@/components/rpm-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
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
import { api, type Account, type Channel, type Feature } from '@/lib/api'
import { PLATFORM_LABELS } from '@/lib/format'
import { hasYouTube, useNetworkOn } from '@/lib/networks'
import { useIsGuest } from '@/lib/session'
import type { Act } from '@/lib/use-channel-actions'

function accountName(account: Account) {
  return `${PLATFORM_LABELS[account.platform]} ${account.handle ?? account.platform_id ?? ''}`.trim()
}

/** The one menu of a channel: rename, its features, its accounts, archive. */
export function ChannelMenu({
  channel,
  others,
  featureList,
  act,
  onRename,
  onEditEmail,
  onArchived,
}: {
  channel: Channel
  others: Channel[]
  featureList: Feature[]
  act: Act
  onRename: () => void
  onEditEmail: () => void
  onArchived?: () => void
}) {
  const [editingRpm, setEditingRpm] = useState(false)
  const [connectingInstagram, setConnectingInstagram] = useState(false)
  const [addingNetwork, setAddingNetwork] = useState(false)
  // A dialog opened from the menu gives focus back to its button.
  const trigger = useRef<HTMLButtonElement>(null)
  const on = useNetworkOn()
  // Emails are read from the server's mailbox, which is the owner's.
  const guest = useIsGuest()
  const missing =
    (on('youtube') && !hasYouTube(channel)) ||
    (on('instagram') && !channel.accounts.some((a) => a.platform === 'instagram' && !a.archived_at))
  const money = on('youtube') && (channel.features.money ?? true) && channel.accounts.some((a) => a.platform === 'youtube' && !a.archived_at)
  return (
    <>
    {editingRpm && <RpmDialog channelId={channel.id} name={channel.name} act={act} onClose={() => setEditingRpm(false)} />}
    {connectingInstagram && <InstagramDialog channel={channel} returnTo={trigger} onClose={() => setConnectingInstagram(false)} />}
    {addingNetwork && <ChannelDialog channel={channel} returnTo={trigger} onClose={() => setAddingNetwork(false)} />}
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button ref={trigger} variant="ghost" size="icon" className="-my-1 size-8" aria-label={`Actions for ${channel.name}`}>
          <Ellipsis aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        {missing && (
          <DropdownMenuItem onSelect={() => setAddingNetwork(true)}>
            <Plus aria-hidden="true" />
            Add a network
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={onRename}>
          <Pencil aria-hidden="true" />
          Rename
        </DropdownMenuItem>
        {!guest && (
          <DropdownMenuItem onSelect={onEditEmail}>
            <Mail aria-hidden="true" />
            Channel email
          </DropdownMenuItem>
        )}
        {money && (
          <DropdownMenuItem onSelect={() => setEditingRpm(true)}>
            <CircleDollarSign aria-hidden="true" />
            RPM
          </DropdownMenuItem>
        )}
        {on('youtube') && <GoogleMenuItems channel={channel} act={act} />}
        {on('instagram') && (
          <InstagramMenuItems channel={channel} act={act} onConnect={() => setConnectingInstagram(true)} />
        )}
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
          onSelect={async () => {
            const archived = await act(
              () => api.updateChannel(channel.id, { archived: true }),
              `${channel.name} archived.`,
            )
            if (archived) onArchived?.()
          }}
        >
          <Archive aria-hidden="true" />
          Archive channel
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
    </>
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
          onSelect={() => act(() => api.disconnectGoogle(channel.id), `Google disconnected from ${channel.name}. Private figures erased.`)}
        >
          <Unplug aria-hidden="true" />
          Disconnect Google
        </DropdownMenuItem>
      )}
    </>
  )
}

export function RenameForm({ channel, onDone, act }: { channel: Channel; onDone: () => void; act: Act }) {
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
export function EmailDialog({ channel, onClose, act }: { channel: Channel; onClose: () => void; act: Act }) {
  const suggested = channel.email_alias ? null : channel.email_suggestion
  const [email, setEmail] = useState(channel.email_alias ?? suggested ?? '')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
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
      <DialogContent>
        <DialogHeader
          title="Channel email"
          help={
            suggested
              ? 'Found in the channel description: check it, then save.'
              : 'YouTube does not share it, so type it once. Empty removes it.'
          }
        />
        <DialogBody asChild>
          <form onSubmit={submit} noValidate>
            <Field
              name="email_alias"
              label="Email address"
              type="email"
              placeholder="channel@example.com"
              value={email}
              onChange={setEmail}
              error={error ?? undefined}
            />
            <DialogFooter>
              <Button type="submit" size="lg" disabled={saving}>
                {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
                Save
              </Button>
              <Button type="button" variant="outline" size="lg" onClick={onClose}>
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogBody>
      </DialogContent>
    </Dialog>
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
