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
import { PERIODS, setFilter, type Filter } from '@/lib/filter'
import { cn } from '@/lib/utils'

/** A dot for a channel with something to do in the Today list, with its words. */
function NeedsLook() {
  return (
    <span className="ml-auto flex items-center pl-2" title="Needs a look">
      <span aria-hidden="true" className="size-2 rounded-full bg-foreground" />
      <span className="sr-only">, needs a look</span>
    </span>
  )
}

/**
 * The choice at the top of a page's content. `channels` is left out where the page is not
 * filtered by channel, `periods` where no figure follows the period.
 */
export function FilterBar({
  channels,
  filter,
  periods = true,
}: {
  channels?: FilterChannel[]
  filter: Filter
  periods?: boolean
}) {
  const current = channels?.find((channel) => channel.id === filter.channel)
  return (
    <div role="group" aria-label="Filter" className="flex w-fit max-w-full min-w-0 flex-wrap items-center gap-x-6 gap-y-2 rounded-lg bg-muted px-3 py-2">
      {channels && (
        <div className="flex min-w-0 max-w-full items-center gap-2">
          <span className="text-sm font-semibold">Channel</span>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" className={cn('min-w-0 shrink bg-background', current && 'border-foreground')}>
                {current && <ChannelAvatar name={current.name} url={current.avatar_url} />}
                <span className="sr-only">Channel: </span>
                <span className="max-w-48 truncate">{current?.name ?? 'All channels'}</span>
                <ChevronDown aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-auto max-w-[min(20rem,90vw)] min-w-56">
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
          {current && (
            <Button variant="ghost" size="sm" className="shrink-0" onClick={() => setFilter({ channel: undefined })}>
              Show all
            </Button>
          )}
        </div>
      )}
      {periods && (
        <div role="group" aria-label="Period" className="flex items-center gap-1">
          <span className="mr-1 text-sm font-semibold">Period</span>
          {PERIODS.map((period) => (
            <Button
              key={period}
              size="sm"
              variant={period === filter.period ? 'default' : 'ghost'}
              aria-pressed={period === filter.period}
              className="tabular-nums"
              onClick={() => setFilter({ period })}
            >
              {period} days
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}
