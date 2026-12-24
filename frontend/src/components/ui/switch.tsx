import * as React from 'react'
import { Switch as SwitchPrimitive } from 'radix-ui'

import { cn } from '@/lib/utils'

/** An on/off control. The track is inked when on and hollow when off; a larger area takes the tap. */
function Switch({ className, ...props }: React.ComponentProps<typeof SwitchPrimitive.Root>) {
  return (
    <SwitchPrimitive.Root
      data-slot="switch"
      className={cn(
        'group/switch relative inline-flex h-4 w-7 shrink-0 cursor-pointer items-center rounded-full border-[1.5px] border-(--switch-ink) outline-none [--switch-ink:var(--foreground)] [--switch-paper:var(--background)] transition-colors after:absolute after:-inset-2 focus-visible:ring-3 focus-visible:ring-ring data-checked:bg-(--switch-ink) motion-reduce:transition-none',
        className,
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb
        data-slot="switch-thumb"
        className="pointer-events-none block size-2.5 translate-x-[1.5px] rounded-full bg-(--switch-ink) transition-transform data-checked:translate-x-[13.5px] data-checked:bg-(--switch-paper) motion-reduce:transition-none"
      />
    </SwitchPrimitive.Root>
  )
}

export { Switch }
