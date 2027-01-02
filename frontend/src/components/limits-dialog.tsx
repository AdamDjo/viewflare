import { useState, type FormEvent } from 'react'
import { Check, LoaderCircle } from 'lucide-react'

import { Field } from '@/components/field'
import { Button } from '@/components/ui/button'
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from '@/components/ui/dialog'
import { api, toApiError, type Limits, type Person } from '@/lib/api'
import { useReturnFocus } from '@/lib/use-return-focus'

// What the server accepts.
const MOST = { channels: 1000, units: 9000 }

const text = (value: number | null) => (value === null ? '' : String(value))

/** A whole number from 0 to `most`; null for an empty field, undefined for anything else. */
function read(value: string, most: number): number | null | undefined {
  if (value.trim() === '') return null
  const number = Number(value)
  return Number.isInteger(number) && number >= 0 && number <= most ? number : undefined
}

/** The limits of one guest, where an empty field is the default; or, without `person`, the
 * default every guest gets. */
export function LimitsDialog({
  person,
  defaults,
  onClose,
  onSaved,
}: {
  person?: Person
  defaults: Limits
  onClose: () => void
  onSaved: () => void
}) {
  const [channels, setChannels] = useState(text(person ? person.channels : defaults.channels))
  const [units, setUnits] = useState(text(person ? person.units : defaults.units))
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const restoreFocus = useReturnFocus()
  const values = { channels: read(channels, MOST.channels), units: read(units, MOST.units) }
  // Only one person's field may be left empty.
  const wrong = (value: number | null | undefined) => value === undefined || (!person && value === null)
  const invalid = wrong(values.channels) || wrong(values.units)

  async function save(event: FormEvent) {
    event.preventDefault()
    if (invalid) return
    setSaving(true)
    setFailure(null)
    try {
      if (person) await api.savePersonLimits(person.id, { channels: values.channels!, units: values.units! })
      else await api.saveDefaultLimits({ channels: values.channels!, units: values.units! })
      onSaved()
    } catch (caught) {
      setFailure(toApiError(caught).message)
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent onCloseAutoFocus={restoreFocus}>
        <DialogHeader
          title={person ? `Limits of ${person.name ?? person.email}` : 'Guest limits'}
          help={person ? 'Leave a field empty for the default.' : 'For every guest without limits of their own.'}
        />
        <DialogBody asChild>
          <form noValidate onSubmit={(event) => void save(event)}>
            <Field
              name="channels"
              label="YouTube channels"
              type="number"
              placeholder={person ? String(defaults.channels) : undefined}
              value={channels}
              onChange={setChannels}
              error={wrong(values.channels) ? `A number from 0 to ${MOST.channels}.` : undefined}
            />
            <Field
              name="units"
              label="YouTube units a day"
              type="number"
              placeholder={person ? String(defaults.units) : undefined}
              hint="A followed channel costs 40 to 100 a day."
              value={units}
              onChange={setUnits}
              error={wrong(values.units) ? `A number from 0 to ${MOST.units}.` : undefined}
            />
            {failure && (
              <p role="alert" className="text-sm text-destructive">
                {failure}
              </p>
            )}
            <DialogFooter>
              <Button type="submit" disabled={saving || invalid}>
                {saving ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
                Save
              </Button>
              <Button type="button" variant="ghost" onClick={onClose}>
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}
