import { ChevronDown, Plus, X } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { FilterChannel } from '@/lib/api'
import { appHref, PERIODS, setFilter, type Filter } from '@/lib/filter'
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
 * The filter at the end of the title row, in the same place on every page. `periods` is off where
 * no figure follows the period.
 */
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
    <div role="group" aria-label="Filter" className="flex min-w-0 items-center justify-between gap-2 sm:justify-start sm:gap-3">
      <div className="flex min-w-0 items-center gap-1">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" className="h-10 min-w-0 shrink border-2 border-foreground font-semibold dark:border-foreground">
              {current && <ChannelAvatar name={current.name} url={current.avatar_url} />}
              <span className="sr-only">Channel: </span>
              <span className="max-w-28 truncate sm:max-w-48">{current?.name ?? 'All channels'}</span>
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
            <DropdownMenuSeparator />
            <DropdownMenuItem asChild>
              <a href={appHref('#/settings?add=channel')}>
                <Plus aria-hidden="true" />
                Add a channel
              </a>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {current && (
          <Button variant="ghost" size="icon" className="size-10 shrink-0" aria-label="Show all channels" title="All channels" onClick={() => setFilter({ channel: undefined })}>
            <X aria-hidden="true" />
          </Button>
        )}
      </div>
      {periods && (
        <div role="group" aria-label="Period" className="flex h-10 shrink-0 items-center rounded-lg border-2 border-foreground p-0.5">
          {PERIODS.map((period) => (
            <button
              key={period}
              type="button"
              aria-pressed={period === filter.period}
              aria-label={`${period} days`}
              className={cn(
                'h-full rounded-md px-2 text-sm tabular-nums outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:px-3',
                period === filter.period ? 'bg-foreground font-semibold text-background' : 'text-muted-foreground hover:text-foreground',
              )}
              onClick={() => setFilter({ period })}
            >
              {period}d
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
