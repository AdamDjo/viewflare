import { useEffect, useState } from 'react'
import { LoaderCircle, TriangleAlert } from 'lucide-react'

import { BrandMark } from '@/components/brand-mark'
import { Button } from '@/components/ui/button'
import { api, toApiError } from '@/lib/api'

type Message = { title: string; text: string; error?: boolean }

const WELCOME: Message = { title: 'Sign in', text: 'Your channels, after one step with Google.' }
const INVITED: Message = { title: "You're invited", text: 'Continue with Google to create your account.' }

// Fixed words for each outcome the API names: nothing from the address reaches the page.
const MESSAGES: Record<string, Message> = {
  invitation_needed: {
    title: 'Invitation needed',
    text: 'There is no account for this Google address. Ask the owner for an invitation link.',
  },
  invitation_invalid: {
    title: 'Invitation expired',
    text: 'This link was already used, revoked or is too old. Ask the owner for a new one.',
  },
  refused: { title: 'Access refused', text: 'This Google account cannot use this ViewFlare.', error: true },
  unverified: {
    title: 'Email not verified',
    text: 'Google has not verified the address of this account. Verify it, then try again.',
    error: true,
  },
  too_many: { title: 'Too many attempts', text: 'Wait 15 minutes, then try again.', error: true },
  failed: { title: 'Sign-in not finished', text: 'Something went wrong on the way to Google. Try again.', error: true },
  ended: { title: 'Sign in again', text: 'Your session ended.' },
}

const LINK = 'underline decoration-1 hover:decoration-2'

export function SignInPage({
  error,
  invitation,
  publicPages,
}: {
  error: string | null
  invitation: string | null
  publicPages: boolean
}) {
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const message = error ? (MESSAGES[error] ?? MESSAGES.failed) : invitation ? INVITED : WELCOME

  useEffect(() => {
    document.title = `${message.title} · ViewFlare`
  }, [message])

  // Coming back from Google with the Back button restores the page as it was left.
  useEffect(() => {
    const restore = (event: PageTransitionEvent) => event.persisted && setBusy(false)
    window.addEventListener('pageshow', restore)
    return () => window.removeEventListener('pageshow', restore)
  }, [])

  async function signIn() {
    setBusy(true)
    setFailure(null)
    try {
      const { url } = await api.startSignIn(invitation)
      sessionStorage.removeItem('viewflare.youtube.later')
      window.location.assign(url)
    } catch (caught) {
      setFailure(toApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <main className="flex min-h-svh flex-col items-center justify-center gap-6 p-4 sm:p-6">
      <p className="flex items-center gap-3">
        <BrandMark className="size-10 text-sidebar-primary" />
        <span data-wordmark className="font-heading text-3xl font-extrabold uppercase">
          ViewFlare
        </span>
      </p>
      <div className="frame flex w-full max-w-md flex-col gap-6 p-6 sm:p-8">
        <div className="flex flex-col gap-2" role={message.error ? 'alert' : undefined}>
          <h1 className="font-heading text-3xl leading-none font-extrabold text-balance uppercase">
            {message.title}
          </h1>
          <p className="flex items-start gap-2 text-pretty text-muted-foreground">
            {message.error && <TriangleAlert className="mt-1 size-4 shrink-0 text-destructive" aria-hidden="true" />}
            {message.text}
          </p>
        </div>
        <Button size="lg" onClick={() => void signIn()} disabled={busy}>
          {busy && <LoaderCircle className="animate-spin" aria-hidden="true" />}
          Continue with Google
        </Button>
        {failure && (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        {publicPages && (
          <p className="text-sm text-pretty text-muted-foreground">
            By continuing, you accept the <a className={LINK} href="/terms">terms</a>, the{' '}
            <a className={LINK} href="/privacy">privacy policy</a> and the{' '}
            <a className={LINK} href="https://www.youtube.com/t/terms">YouTube Terms of Service</a>.
          </p>
        )}
      </div>
    </main>
  )
}
