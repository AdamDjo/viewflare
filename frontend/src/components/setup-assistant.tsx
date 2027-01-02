import { useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { Check, ChevronDown, ExternalLink } from 'lucide-react'

import { ErrorLine, ExternalLinkText, GoogleSetup, YouTubeKeyForm } from '@/components/connections'
import { KeyPicture } from '@/components/setup-pictures'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { api, toApiError, type Connections } from '@/lib/api'
import { announceConnectionsChanged, onSetupSignal } from '@/lib/setup-events'
import { SignedInUser } from '@/lib/session'
import { cn } from '@/lib/utils'

const DISMISSED = 'viewflare.setup.dismissed'

// One click enables the three APIs (YouTube Data, Analytics and Reporting) in a project.
const ENABLE_APIS_URL =
  'https://console.cloud.google.com/flows/enableapi?apiid=youtube.googleapis.com,youtubeanalytics.googleapis.com,youtubereporting.googleapis.com'
const CREDENTIALS_URL = 'https://console.cloud.google.com/apis/credentials'

type StepId = 'apis' | 'youtube' | 'google' | 'channels'

/** Step by step setup of the keys. Opens by itself on a first launch, or from Settings. */
export function SetupAssistant({ offerYouTube }: { offerYouTube: boolean }) {
  const user = useContext(SignedInUser)
  const [later, setLater] = useState(() => sessionStorage.getItem('viewflare.youtube.later') === '1')
  function defer() {
    sessionStorage.setItem('viewflare.youtube.later', '1')
    setLater(true)
  }
  const [open, setOpen] = useState(false)
  const [data, setData] = useState<Connections | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [shown, setShown] = useState<StepId | null>(null)

  const load = useCallback(async () => {
    try {
      const next = await api.connections()
      setData(next)
      return next
    } catch {
      return null
    }
  }, [])

  // First launch: nothing set up, and the assistant not dismissed before.
  useEffect(() => {
    void load().then((first) => {
      if (first?.setup.nothing_set_up && !localStorage.getItem(DISMISSED)) setOpen(true)
    })
  }, [load])

  useEffect(
    () =>
      onSetupSignal('open', () => {
        setShown(null)
        void load()
        setOpen(true)
      }),
    [load],
  )

  function close() {
    localStorage.setItem(DISMISSED, '1')
    setOpen(false)
  }

  async function changed() {
    setFailure(null)
    setShown(null)
    await load()
    announceConnectionsChanged()
  }

  async function connect(channelId: number) {
    setFailure(null)
    try {
      const { url } = await api.connectGoogle(channelId)
      window.location.assign(url)
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
  }

  const [connecting, setConnecting] = useState(false)

  async function addWithGoogle() {
    setConnecting(true)
    setFailure(null)
    try {
      const { url } = await api.connectGoogleNew()
      window.location.assign(url)
    } catch (caught) {
      setConnecting(false)
      setFailure(toApiError(caught).message)
    }
  }

  async function apisDone() {
    try {
      await api.apisEnabled()
      await changed()
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
  }

  if (user && offerYouTube && !open && !later && data && data.google.state !== 'not_set_up' && !data.channels.length) {
    return (
      <Dialog open onOpenChange={(next) => !next && defer()}>
        <DialogContent>
          <DialogHeader title="Connect your YouTube channel" help="Choose one channel in Google to see its videos and Studio stats. You can add more later." />
          <DialogBody>
            <p className="text-sm text-muted-foreground">
              Google may show a Brand Account name instead of your channel name. ViewFlare only reads your data.
            </p>
            <ErrorLine message={failure} />
            <DialogFooter>
              <Button disabled={connecting} onClick={() => void addWithGoogle()}>{connecting ? 'Opening Google…' : 'Connect with Google'}</Button>
              <Button variant="outline" onClick={defer}>Maybe later</Button>
            </DialogFooter>
          </DialogBody>
        </DialogContent>
      </Dialog>
    )
  }

  // The keys are the server's: a guest has nothing to set up.
  if (data && !data.server) return null

  const setup = data?.setup
  const current = setup?.steps.find((step) => !step.done)?.id ?? null
  const expanded = shown ?? current

  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader title="Set up ViewFlare" help="Use one Google project for all your YouTube channels." />
        {data && setup && (
          <DialogBody className="gap-4">
            <div>
              <p className="text-sm font-medium">
                {setup.done === setup.total ? 'All done' : `${setup.done} of ${setup.total} done`}
                <span className="font-normal text-muted-foreground"> · about {setup.minutes} minutes</span>
              </p>
              <div
                role="progressbar"
                aria-label="Setup progress"
                aria-valuemin={0}
                aria-valuemax={setup.total}
                aria-valuenow={setup.done}
                className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted"
              >
                <div className="h-full bg-primary" style={{ width: `${(setup.done / setup.total) * 100}%` }} />
              </div>
            </div>

            <ol className="flex flex-col gap-2">
              <Step
                n={1}
                title="Enable YouTube in Google Cloud"
                done={setup.steps[0].done}
                open={expanded === 'apis'}
                onToggle={() => setShown(expanded === 'apis' ? current : 'apis')}
              >
                <p className="text-sm">
                  Google asks you to pick or create a project, then click <strong>Enable</strong>. It turns on all
                  three YouTube APIs at once.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button asChild>
                    <a href={ENABLE_APIS_URL} target="_blank" rel="noopener noreferrer">
                      Open Google Cloud
                      <ExternalLink aria-hidden="true" />
                    </a>
                  </Button>
                  <Button variant="outline" onClick={apisDone}>
                    I turned them on
                  </Button>
                </div>
              </Step>
              <Step
                n={2}
                title="Your YouTube key"
                done={setup.steps[1].done}
                open={expanded === 'youtube'}
                onToggle={() => setShown(expanded === 'youtube' ? current : 'youtube')}
              >
                <p className="text-sm">
                  Find or create a key on the <ExternalLinkText href={CREDENTIALS_URL}>Credentials page</ExternalLinkText>,
                  then paste it here. ViewFlare tests it right away.
                </p>
                <div className="max-w-sm">
                  <KeyPicture />
                </div>
                <YouTubeKeyForm data={data} onSaved={changed} />
              </Step>
              <Step
                n={3}
                title="Set up YouTube access"
                done={setup.steps[2].done}
                open={expanded === 'google'}
                onToggle={() => setShown(expanded === 'google' ? current : 'google')}
              >
                <GoogleSetup data={data} onSaved={changed} />
              </Step>
              <Step
                n={4}
                title="Connect your channels"
                done={setup.steps[3].done}
                open={expanded === 'channels'}
                onToggle={() => setShown(expanded === 'channels' ? current : 'channels')}
              >
                <p className="text-sm">
                  Each channel signs in to Google once. Pick the Google account that owns it. To add another channel later, use Add a channel in Settings.
                </p>
                {data.google.state === 'not_set_up' && (
                  <p className="text-sm text-muted-foreground">Finish step 3 first.</p>
                )}
                {data.channels.length === 0 && (
                  <>
                    <p className="text-sm text-muted-foreground">No channel yet. Sign in with Google and pick one.</p>
                    <div>
                      <Button
                        disabled={connecting || data.google.state === 'not_set_up'}
                        onClick={() => void addWithGoogle()}
                      >
                        Add a channel with Google
                      </Button>
                    </div>
                  </>
                )}
                <ul className="flex flex-col divide-y divide-border">
                  {data.channels.map((channel) => (
                    <li key={channel.id} className="flex items-center gap-3 py-2">
                      <span className="min-w-0 flex-1 truncate text-sm font-medium">{channel.name}</span>
                      <span
                        className={cn(
                          'text-sm',
                          channel.connected ? 'text-foreground' : 'text-muted-foreground',
                          channel.needs_reconnect && 'text-destructive',
                        )}
                      >
                        {channel.connected ? 'Connected' : channel.needs_reconnect ? 'Reconnect' : 'Not connected'}
                      </span>
                      {!channel.connected && (
                        <Button
                          size="sm"
                          disabled={connecting || data.google.state === 'not_set_up'}
                          onClick={() => void connect(channel.id)}
                        >
                          Connect Google
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              </Step>
            </ol>

            <ErrorLine message={failure} />
            <DialogFooter className="sm:justify-end">
              <Button variant={setup.done === setup.total ? 'default' : 'outline'} onClick={close}>
                {setup.done === setup.total ? 'Finish' : 'Not now'}
              </Button>
            </DialogFooter>
          </DialogBody>
        )}
      </DialogContent>
    </Dialog>
  )
}

function Step({
  n,
  title,
  done,
  open,
  onToggle,
  children,
}: {
  n: number
  title: string
  done: boolean
  open: boolean
  onToggle: () => void
  children: ReactNode
}) {
  return (
    <li className="rounded-md border border-border">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-3 px-3 py-2.5 text-left"
      >
        <span
          className={cn(
            'grid size-6 shrink-0 place-items-center rounded-full text-xs font-semibold',
            done ? 'bg-emerald-600 text-white' : 'border border-border text-muted-foreground',
          )}
        >
          {done ? <Check className="size-3.5" aria-label="Done" /> : n}
        </span>
        <span className="flex-1 text-sm font-medium">{title}</span>
        <ChevronDown className={cn('size-4 text-muted-foreground transition-transform', open && 'rotate-180')} aria-hidden="true" />
      </button>
      {open && <div className="flex flex-col gap-3 border-t border-border p-3">{children}</div>}
    </li>
  )
}
