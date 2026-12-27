import { appHref } from '@/lib/filter'
import { CALENDAR } from '@/lib/routes'
import { cn } from '@/lib/utils'

const VIEWS = [
  { id: 'list', label: 'List', href: '#/videos' },
  { id: 'calendar', label: 'Calendar', href: CALENDAR },
] as const

/** The two ways to look at Videos. Links, so each has its own address. */
export function VideosViews({ current }: { current: (typeof VIEWS)[number]['id'] }) {
  return (
    <nav aria-label="Videos view" className="frame flex w-fit gap-1 p-1">
      {VIEWS.map((view) => (
        <a
          key={view.id}
          href={appHref(view.href)}
          aria-current={view.id === current ? 'page' : undefined}
          className={cn(
            'inline-flex min-h-9 items-center rounded-md px-4 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-ring',
            view.id === current ? 'bg-foreground text-background' : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {view.label}
        </a>
      ))}
    </nav>
  )
}
