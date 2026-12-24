import { useCallback, useState, type FormEvent } from 'react'
import { Check, LoaderCircle } from 'lucide-react'

import { Field } from '@/components/field'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { api, toApiError, type ApiError, type TypedRpm } from '@/lib/api'
import type { Act } from '@/lib/use-channel-actions'
import { useRequest } from '@/lib/use-request'

const CURRENCIES = ['USD', 'EUR', 'GBP', 'CAD', 'AUD', 'CHF']
const FORMATS = [
  ['video', 'Long videos'],
  ['short', 'Shorts'],
] as const

/** The RPM range the user types for a channel, per format. */
export function RpmDialog({ channelId, name, onClose, act }: { channelId: number; name: string; onClose: () => void; act: Act }) {
  const load = useCallback((signal: AbortSignal) => api.rpm(channelId, signal), [channelId])
  const { state } = useRequest(load)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader title={`RPM · ${name}`} help="Revenue per 1,000 views. Empty removes it." />
        {state.status === 'success' ? (
          <RpmForm channelId={channelId} name={name} saved={state.data} onClose={onClose} act={act} />
        ) : state.status === 'error' ? (
          <p role="alert" className="text-sm text-destructive">
            Could not load the RPM.
          </p>
        ) : (
          <Skeleton className="h-40 w-full" />
        )}
      </DialogContent>
    </Dialog>
  )
}

function RpmForm({ channelId, name, saved, onClose, act }: { channelId: number; name: string; saved: TypedRpm; onClose: () => void; act: Act }) {
  const [currency, setCurrency] = useState(saved.currency)
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      FORMATS.flatMap(([format]) => [
        [`${format}_low`, saved[format]?.low.toString() ?? ''],
        [`${format}_high`, saved[format]?.high.toString() ?? ''],
      ]),
    ),
  )
  const [error, setError] = useState<ApiError | null>(null)
  const [saving, setSaving] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    const range = (format: string) => ({ low: values[`${format}_low`], high: values[`${format}_high`] })
    try {
      await api.saveRpm(channelId, { currency, video: range('video'), short: range('short') })
    } catch (caught) {
      setError(toApiError(caught))
      setSaving(false)
      return
    }
    await act(() => Promise.resolve(), `RPM of ${name} saved.`)
    onClose()
  }

  return (
    <DialogBody asChild>
      <form onSubmit={submit} noValidate>
        <label className="flex items-center gap-3 text-sm font-medium">
          Currency
          <select
            value={currency}
            onChange={(event) => setCurrency(event.target.value)}
            className="h-9 rounded-md border border-input bg-background px-2"
          >
            {CURRENCIES.map((code) => (
              <option key={code}>{code}</option>
            ))}
          </select>
        </label>
        {FORMATS.map(([format, label]) => (
          <fieldset key={format} className="flex flex-col gap-2">
            <legend className="mb-2 font-semibold">{label}</legend>
            <div className="grid grid-cols-2 gap-3">
              {(['low', 'high'] as const).map((end) => {
                const field = `${format}_${end}`
                return (
                  <Field
                    key={field}
                    name={field}
                    type="text"
                    label={end === 'low' ? 'Low' : 'High'}
                    value={values[field]}
                    onChange={(value) => setValues((all) => ({ ...all, [field]: value }))}
                    error={error?.field === field ? error.message : undefined}
                  />
                )
              })}
            </div>
          </fieldset>
        ))}
        {error && !/_(low|high)$/.test(error.field ?? '') && (
          <p role="alert" className="text-sm text-destructive">
            {error.message}
          </p>
        )}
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
  )
}
