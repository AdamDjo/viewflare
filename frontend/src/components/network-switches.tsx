import { useCallback, useState } from 'react'

import { Switch } from '@/components/ui/switch'
import { api, toApiError, type NetworkState } from '@/lib/api'
import { PLATFORM_LABELS } from '@/lib/format'
import { announceChannelsChanged } from '@/lib/setup-events'
import { useRequest } from '@/lib/use-request'

/** Settings > Networks: one switch per network, for the whole app. The last one on stays. */
export function NetworkSwitches({ say }: { say: (text: string) => void }) {
  const { state, refresh } = useRequest(useCallback((signal: AbortSignal) => api.networks(signal), []))
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  if (state.status !== 'success') return null
  const on = state.data.filter((network) => network.on)

  async function change({ id }: NetworkState, next: boolean) {
    // Not `disabled` while saving: that would drop the keyboard focus.
    if (busy) return
    setBusy(true)
    setFailure(null)
    try {
      await api.switchNetwork(id, next)
      say(`${PLATFORM_LABELS[id]} ${next ? 'on' : 'off'}`)
      refresh()
      announceChannelsChanged()
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
    setBusy(false)
  }

  return (
    <section aria-labelledby="networks-heading" className="flex flex-col gap-2">
      <h2 id="networks-heading" className="font-heading text-2xl leading-none font-extrabold uppercase">
        Networks
      </h2>
      <ul className="frame flex flex-col divide-y divide-border px-4">
        {state.data.map((network) => {
          const last = network.on && on.length === 1
          return (
            <li key={network.id} className="flex min-h-12 items-center gap-3">
              <label htmlFor={`network-${network.id}`} className="flex-1 font-medium">
                {PLATFORM_LABELS[network.id]}
              </label>
              {last && (
                <span id="network-last" className="text-sm text-muted-foreground">
                  At least one stays on
                </span>
              )}
              <Switch
                id={`network-${network.id}`}
                checked={network.on}
                disabled={last}
                aria-describedby={last ? 'network-last' : undefined}
                onCheckedChange={(next) => void change(network, next)}
                className="after:-inset-x-2 after:-inset-y-2.5"
              />
            </li>
          )
        })}
      </ul>
      {failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
    </section>
  )
}
