import type { Route, RouteId } from '@/lib/routes'

const PLANS: Partial<Record<RouteId, string>> = {
  inbox: 'Unread emails for each channel’s contact address.',
}

/** Placeholder for pages planned but not built yet. */
export function ComingSoonPage({ route }: { route: Route }) {
  return (
    <section
      aria-labelledby="coming-soon-title"
      className="frame flex w-full flex-col gap-3 p-6 sm:p-8"
    >
      <route.icon className="size-6 text-muted-foreground" aria-hidden="true" />
      <h2 id="coming-soon-title" className="font-heading text-2xl leading-none font-extrabold uppercase">
        {route.label} is not built yet
      </h2>
      <p className="max-w-[60ch] text-pretty text-muted-foreground">{PLANS[route.id]}</p>
    </section>
  )
}
