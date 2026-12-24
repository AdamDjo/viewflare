import { useState } from 'react'

import { Switch } from '@/components/ui/switch'
import { api, type FilterChannel } from '@/lib/api'
import { announceChannelsChanged } from '@/lib/setup-events'
import { cn } from '@/lib/utils'

/**
 * The switch of one channel's row in the side menu: one click, a short confirmation, and an
 * error that stays under the row. It sits beside the row's link, never inside it.
 */
export function ChannelSwitch({ channel, say, className }: { channel: FilterChannel; say: (text: string) => void; className?: string }) {
  // What was asked, shown until the list of channels says the same.
  const [asked, setAsked] = useState<boolean | null>(null)
  const [failed, setFailed] = useState(false)
  if (asked !== null && asked === !channel.off) setAsked(null)

  async function change(on: boolean) {
    if (asked !== null) return
    setAsked(on)
    setFailed(false)
    try {
      await api.switchChannel(channel.id, on)
    } catch {
      setAsked(null)
      setFailed(true)
      return
    }
    say(`${channel.name} ${on ? 'on' : 'off'}`)
    announceChannelsChanged()
  }

  const on = asked ?? !channel.off
  return (
    <>
      <Switch
        checked={on}
        onCheckedChange={change}
        aria-label={`${channel.name} channel`}
        title={on ? 'Turn off' : 'Turn on'}
        className={cn(
          'absolute top-2 right-2.5 after:-inset-x-2 after:-inset-y-2.5',
          // The collapsed menu has no room beside the avatar: the switch goes under it.
          'group-data-[collapsible=icon]:static group-data-[collapsible=icon]:mx-auto group-data-[collapsible=icon]:mt-1 group-data-[collapsible=icon]:flex group-data-[collapsible=icon]:after:-inset-y-0.5',
          className,
        )}
      />
      {failed && (
        <p role="alert" className="px-2 pt-1 text-xs font-semibold group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:text-center">
          <span className="group-data-[collapsible=icon]:hidden">Not saved. Try again.</span>
          <span aria-hidden="true" className="hidden group-data-[collapsible=icon]:inline">!</span>
        </p>
      )}
    </>
  )
}
