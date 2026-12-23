import { cn } from '@/lib/utils'

/** A channel's picture, or its first letter while it has none. */
export function ChannelAvatar({ name, url, className }: { name: string; url: string | null; className?: string }) {
  return url ? (
    <img src={url} alt="" referrerPolicy="no-referrer" className={cn('size-5 shrink-0 rounded-full object-cover', className)} />
  ) : (
    <span
      aria-hidden="true"
      className={cn('grid size-5 shrink-0 place-items-center rounded-full bg-muted text-xs font-bold text-foreground uppercase', className)}
    >
      {name.slice(0, 1)}
    </span>
  )
}
