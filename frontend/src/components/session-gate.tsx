import { useCallback, useEffect, useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { api, onSignedOut } from '@/lib/api'
import { useHash } from '@/lib/filter'
import { PublicPages, SignedInUser } from '@/lib/session'
import { useRequest } from '@/lib/use-request'
import { SignInPage } from '@/pages/sign-in'

const INVITE = '#/invite/'
const STORED = 'viewflare-invitation'

/** The invitation of the link just opened, kept for this tab so a second try still has it. */
function useInvitation(hash: string): string | null {
  const fromLink = hash.startsWith(INVITE) ? hash.slice(INVITE.length) : null
  useEffect(() => {
    if (fromLink) sessionStorage.setItem(STORED, fromLink)
  }, [fromLink])
  return fromLink ?? sessionStorage.getItem(STORED)
}

/** Shows the app, or the sign-in screen when accounts are on and nobody is signed in. */
export function SessionGate({ children }: { children: ReactNode }) {
  const { state, reload } = useRequest(useCallback((signal: AbortSignal) => api.session(signal), []))
  const [ended, setEnded] = useState(false)
  const hash = useHash()
  const invitation = useInvitation(hash)
  // The app is taken down with the session, so nothing keeps asking: no loop.
  useEffect(() => onSignedOut(() => setEnded(true)), [])

  const session = state.status === 'success' ? state.data : null
  const user = ended ? null : (session?.user ?? null)
  const open = session !== null && (!session.accounts || user !== null)

  useEffect(() => {
    if (!open) return
    sessionStorage.removeItem(STORED)
    if (hash.startsWith(INVITE) || hash.startsWith('#/sign-in')) window.location.replace('#/')
  }, [open, hash])

  if (state.status === 'loading') return null
  if (state.status === 'error') {
    return (
      <main className="flex min-h-svh flex-col items-center justify-center gap-4 p-6 text-center">
        <p role="alert">Can't reach the ViewFlare API.</p>
        <Button variant="outline" onClick={reload}>
          Try again
        </Button>
      </main>
    )
  }
  const publicPages = session?.public_pages === true
  if (open) {
    return (
      <PublicPages.Provider value={publicPages}>
        <SignedInUser.Provider value={user}>{children}</SignedInUser.Provider>
      </PublicPages.Provider>
    )
  }
  const error = new URLSearchParams(hash.split('?')[1] ?? '').get('error')
  return <SignInPage error={error ?? (ended ? 'ended' : null)} invitation={invitation} publicPages={publicPages} />
}
