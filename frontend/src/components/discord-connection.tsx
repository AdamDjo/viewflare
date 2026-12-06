import { useCallback, useState, type FormEvent } from 'react'
import { LoaderCircle, Send } from 'lucide-react'

import { ErrorLine, TextField } from '@/components/connections'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { api, ApiError, toApiError, type Connections } from '@/lib/api'
import { useRequest } from '@/lib/use-request'

/** Set up the daily summary: the webhook URL, the time, and a look at today's summary. */
export function DiscordDialog({
  open,
  data,
  onClose,
  onSaved,
  notify,
}: {
  open: boolean
  data: Connections
  onClose: () => void
  onSaved: () => void
  notify: (text: string) => void
}) {
  const discord = data.discord
  const fromEnv = discord.source === 'env'
  const [url, setUrl] = useState('')
  const [time, setTime] = useState(discord.time)
  const [error, setError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState<'save' | 'test' | null>(null)
  const canUseSaved = discord.url_set

  async function run(which: 'save' | 'test', action: () => Promise<unknown>) {
    setBusy(which)
    setError(null)
    try {
      await action()
      return true
    } catch (caught) {
      setError(toApiError(caught))
      return false
    } finally {
      setBusy(null)
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (await run('save', () => api.saveDiscord(fromEnv ? '' : url, time))) onSaved()
  }

  async function test() {
    if (await run('test', () => api.testDiscord(fromEnv ? '' : url))) notify('Test sent. Look in your Discord channel.')
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader
          title="Set up Discord"
          help="Each morning, ViewFlare posts a short summary in a channel of your Discord server."
        />
        <DialogBody asChild>
          <form method="post" onSubmit={submit} noValidate>
            {fromEnv ? (
              <p className="text-sm">
                The webhook is set in the <code>.env</code> file. Change it there, then restart ViewFlare.
              </p>
            ) : (
              <TextField
                label="Webhook URL"
                name="webhook_url"
                type="password"
                autoComplete="off"
                placeholder={
                  canUseSaved ? 'Saved. Paste a new one to replace it.' : 'https://discord.com/api/webhooks/…'
                }
                hint="In Discord: Server Settings › Integrations › Webhooks › New Webhook › Copy Webhook URL."
                value={url}
                onChange={(event) => setUrl(event.target.value)}
                error={error?.field === 'webhook_url' ? error.message : undefined}
              />
            )}
            <div className="sm:max-w-40">
              <TextField
                label="Send at"
                name="time"
                type="time"
                required
                hint="This computer's clock."
                value={time}
                onChange={(event) => setTime(event.target.value)}
                error={error?.field === 'time' ? error.message : undefined}
              />
            </div>
            <SummaryPreview />
            <ErrorLine
              message={error && error.field !== 'webhook_url' && error.field !== 'time' ? error.message : null}
            />
            <DialogFooter>
              <Button type="submit" size="lg" disabled={busy !== null || !time || (!url.trim() && !canUseSaved)}>
                {busy === 'save' && <LoaderCircle className="animate-spin" aria-hidden="true" />}
                Save
              </Button>
              <Button
                type="button"
                variant="outline"
                size="lg"
                disabled={busy !== null || (!url.trim() && !canUseSaved)}
                onClick={() => void test()}
              >
                {busy === 'test' ? (
                  <LoaderCircle className="animate-spin" aria-hidden="true" />
                ) : (
                  <Send aria-hidden="true" />
                )}
                Send a test
              </Button>
            </DialogFooter>
          </form>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

/** Today's summary as Discord will show it, read from the stored numbers. */
function SummaryPreview() {
  const { state } = useRequest(useCallback((signal: AbortSignal) => api.summary(signal), []))
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Today's summary</summary>
      {state.status === 'success' && (
        <div className="mt-3 max-h-64 overflow-y-auto rounded-md border border-border bg-muted p-3 tabular-nums">
          {state.data.text.split('\n').map((line, index) => {
            const bold = /^\*\*(.*)\*\*$/.exec(line)
            // Discord's markdown, shown as plain text: no escapes, no link addresses.
            const text = (bold ? bold[1] : line).replace(/ <https:[^>]+>$/, '').replace(/\\(.)/g, '$1')
            return line ? (
              <p key={index} className={bold ? 'font-medium' : undefined}>
                {text}
              </p>
            ) : (
              <div key={index} className="h-2" aria-hidden="true" />
            )
          })}
        </div>
      )}
      {state.status === 'loading' && <Skeleton className="mt-3 h-24 w-full" />}
      {state.status === 'error' && <p className="mt-3 text-destructive">The summary could not be loaded.</p>}
    </details>
  )
}
