import { ChevronDown } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { FilterChannel } from '@/lib/api'
import { PERIODS, setFilter, type Filter, type Period } from '@/lib/filter'

/** A dot for a channel with something to do in the Today list, with its words. */
function NeedsLook() {
  return (
    <span className="ml-auto flex items-center pl-2" title="Needs a look">
      <span aria-hidden="true" className="size-2 rounded-full bg-foreground" />
      <span className="sr-only">, needs a look</span>
    </span>
  )
}

/** The channel and period choice shared by the pages; `periods` is off where no figure follows it. */
export function FilterBar({
  channels,
  filter,
  periods = true,
}: {
  channels: FilterChannel[]
  filter: Filter
  periods?: boolean
}) {
  const current = channels.find((channel) => channel.id === filter.channel)
  return (
    <div role="group" aria-label="Filter" className="flex min-w-0 items-center gap-2">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" className="min-w-0 shrink">
            {current && <ChannelAvatar name={current.name} url={current.avatar_url} />}
            <span className="sr-only">Channel: </span>
            <span className="max-w-48 truncate">{current?.name ?? 'All channels'}</span>
            <ChevronDown aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto max-w-[min(20rem,90vw)] min-w-56">
          <DropdownMenuRadioGroup
            value={String(filter.channel ?? '')}
            onValueChange={(value) => setFilter({ channel: value ? Number(value) : undefined })}
          >
            <DropdownMenuRadioItem value="">All channels</DropdownMenuRadioItem>
            {channels.map((channel) => (
              <DropdownMenuRadioItem key={channel.id} value={String(channel.id)}>
                <ChannelAvatar name={channel.name} url={channel.avatar_url} />
                <span className="truncate">{channel.name}</span>
                {channel.needs_look && <NeedsLook />}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      {periods && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" className="shrink-0 tabular-nums">
              <span className="sr-only">Period: </span>
              {filter.period} days
              <ChevronDown aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="min-w-32">
            <DropdownMenuRadioGroup
              value={String(filter.period)}
              onValueChange={(value) => setFilter({ period: Number(value) as Period })}
            >
              {PERIODS.map((period) => (
                <DropdownMenuRadioItem key={period} value={String(period)}>
                  {period} days
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  )
}
