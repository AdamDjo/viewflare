import { useCallback, useContext, useState, type FormEvent, type ReactNode } from 'react'
import { Download, LoaderCircle, LogOut, Trash2 } from 'lucide-react'

import { ActionNotices } from '@/components/action-notices'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { api, toApiError, type Erasure, type News } from '@/lib/api'
import { SignedInUser } from '@/lib/session'
import { useChannelActions } from '@/lib/use-channel-actions'
import { useReturnFocus } from '@/lib/use-return-focus'
import { useRequest } from '@/lib/use-request'

const WORD = 'delete'

const day = (moment: string) => new Date(moment).toLocaleDateString('en', { day: 'numeric', month: 'short' })

/** A person's own data: a copy, the devices signed in, and deleting it all. */
export function AccountPage() {
  // Null in local mode: nobody signs in, so there is no news and no device to sign out.
  const user = useContext(SignedInUser)
  const { state, reload, refresh } = useRequest(useCallback((signal: AbortSignal) => api.myAccount(signal), []))
  const { say, fail, notice, failure } = useChannelActions(refresh)
  const [exporting, setExporting] = useState(false)
  const [deleting, setDeleting] = useState(false)

  async function download() {
    if (exporting) return
    setExporting(true)
    fail(null)
    try {
      const { file, name } = await api.exportData()
      const link = document.createElement('a')
      link.href = URL.createObjectURL(file)
      link.download = name
      link.click()
      URL.revokeObjectURL(link.href)
      say('Export downloaded.')
    } catch (caught) {
      fail(toApiError(caught).message)
    }
    setExporting(false)
  }

  async function signOutEverywhere() {
    fail(null)
    try {
      await api.signOutEverywhere()
      // A fresh load: nothing of this account stays on the page.
      window.location.assign('/')
    } catch (caught) {
      fail(toApiError(caught).message)
    }
  }

  return (
    <div className="flex w-full flex-col gap-6">
      <ul className="frame flex flex-col divide-y divide-border px-4">
        <Row title="Your data" help="One file, without passwords or keys.">
          {/* Not `disabled` while it works: that would drop the keyboard focus. */}
          <Button variant="outline" aria-busy={exporting} onClick={() => void download()}>
            {exporting ? (
              <LoaderCircle className="animate-spin" aria-hidden="true" />
            ) : (
              <Download aria-hidden="true" />
            )}
            Export
          </Button>
        </Row>
        {user && state.status === 'loading' && (
          <li className="py-3">
            <Skeleton className="h-8 w-full" />
          </li>
        )}
        {state.status === 'success' && state.data.news && <NewsRow news={state.data.news} say={say} fail={fail} />}
        {user && (
          <Row title="Signed-in devices" help="This one included.">
            <Button variant="outline" onClick={() => void signOutEverywhere()}>
              <LogOut aria-hidden="true" />
              Sign out everywhere
            </Button>
          </Row>
        )}
        <Row title={user ? 'Delete my account' : 'Erase my data'} help="This can't be undone.">
          <Button variant="destructive" onClick={() => setDeleting(true)}>
            <Trash2 aria-hidden="true" />
            {user ? 'Delete' : 'Erase'}
          </Button>
        </Row>
      </ul>
      {state.status === 'error' && (
        <p role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          Can't load your account.
          <Button variant="outline" size="sm" onClick={reload}>
            Try again
          </Button>
        </p>
      )}
      <ActionNotices notice={notice} failure={failure} />
      {state.status === 'success' && state.data.erasures.length > 0 && <Erasures erasures={state.data.erasures} />}
      {deleting && <DeleteDialog onClose={() => setDeleting(false)} />}
    </div>
  )
}

function Row({ title, help, id, children }: { title: string; help: string; id?: string; children: ReactNode }) {
  return (
    <li className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-2 py-3">
      <span className="flex min-w-48 flex-1 flex-col">
        {id ? (
          <label htmlFor={id} className="font-medium">
            {title}
          </label>
        ) : (
          <span className="font-medium">{title}</span>
        )}
        <span className="text-sm text-muted-foreground">{help}</span>
      </span>
      {children}
    </li>
  )
}

function NewsRow({ news, say, fail }: { news: News; say: (text: string) => void; fail: (text: string | null) => void }) {
  const [current, setCurrent] = useState(news)
  const [busy, setBusy] = useState(false)

  async function change(on: boolean) {
    if (busy) return
    setBusy(true)
    fail(null)
    try {
      setCurrent(await api.chooseNews(on))
      say(on ? 'News by email on.' : 'News by email off.')
    } catch (caught) {
      fail(toApiError(caught).message)
    }
    setBusy(false)
  }

  return (
    <Row
      id="news"
      title="News by email"
      help={current.chosen_at ? `Chosen on ${day(current.chosen_at)}.` : 'Off unless you turn it on.'}
    >
      <Switch
        id="news"
        checked={current.on}
        onCheckedChange={(on) => void change(on)}
        className="after:-inset-x-2 after:-inset-y-2.5"
      />
    </Row>
  )
}

const ERASED: Record<Erasure['kind'], Partial<Record<Erasure['outcome'], string>>> = {
  account: { erased: 'An account was erased' },
  guest: { erased: "A removed person's data was erased" },
  sign_in: {
    revoked: 'A network revoked a sign-in on a new try',
    gave_up: 'A sign-in was erased here without the network answering',
  },
}

/** For the owner: what was erased, never whose. */
function Erasures({ erasures }: { erasures: Erasure[] }) {
  return (
    <section aria-labelledby="erasures-heading" className="flex flex-col gap-2">
      <h2 id="erasures-heading" className="font-heading text-2xl leading-none font-extrabold uppercase">
        Erased
      </h2>
      <ul className="frame flex flex-col divide-y divide-border px-4">
        {erasures.map((erasure, index) => (
          <li key={index} className="flex min-h-12 items-center gap-4 py-2 text-sm">
            <span className="w-14 shrink-0 text-muted-foreground tabular-nums">{day(erasure.happened_at)}</span>
            {ERASED[erasure.kind][erasure.outcome]}
          </li>
        ))}
      </ul>
    </section>
  )
}

function DeleteDialog({ onClose }: { onClose: () => void }) {
  const user = useContext(SignedInUser)
  const [word, setWord] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const confirmed = word.trim().toLowerCase() === WORD
  const restoreFocus = useReturnFocus()

  async function remove(event: FormEvent) {
    event.preventDefault()
    if (busy || !confirmed) return
    setBusy(true)
    setFailure(null)
    try {
      await api.deleteAccount(word)
      window.location.assign('/')
    } catch (caught) {
      setFailure(toApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent onCloseAutoFocus={restoreFocus}>
        <DialogHeader
          title={user ? 'Delete my account?' : 'Erase my data?'}
          help="Channels, figures and history are erased now, for good."
        />
        <DialogBody asChild>
          <form onSubmit={(event) => void remove(event)}>
            <ul className="flex flex-col gap-1 text-sm">
              <li>YouTube and TikTok are told to revoke access.</li>
              <li>For Instagram, also remove ViewFlare in Instagram's settings.</li>
              {user?.is_owner && (
                <>
                  <li>The server keeps running, with its Google client and YouTube key. Guests keep access.</li>
                  <li>Your saved mailbox and Discord webhook are erased.</li>
                  <li>The next sign-in with the owner's address starts empty.</li>
                </>
              )}
            </ul>
            <label className="flex flex-col gap-2 text-sm font-medium">
              Type {WORD} to confirm
              <Input autoFocus autoComplete="off" value={word} onChange={(event) => setWord(event.target.value)} />
            </label>
            {failure && (
              <p role="alert" className="text-sm text-destructive">
                {failure}
              </p>
            )}
            <DialogFooter>
              <Button type="submit" variant="destructive" disabled={!confirmed || busy}>
                {busy ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Trash2 aria-hidden="true" />}
                {user ? 'Delete my account' : 'Erase my data'}
              </Button>
              <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}
