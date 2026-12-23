import { appHref } from '@/lib/filter'
import { cn } from '@/lib/utils'

/** A channel's name, leading to Overview filtered on it. */
export function ChannelLink({ id, name, className }: { id: number; name: string; className?: string }) {
  return (
    <a href={appHref(`#/?channel=${id}`)} className={cn('rounded-sm underline-offset-4 hover:underline', className)}>
      {name}
    </a>
  )
}
