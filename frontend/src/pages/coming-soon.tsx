import type { Route, RouteId } from '@/lib/routes'

const PLANS: Partial<Record<RouteId, string>> = {
  videos:
    'Every video across your channels with its release date, views, likes and comments, plus YouTube Studio metrics, refreshed every hour.',
  comments:
    'Comments waiting for your answer, each with a link to reply on YouTube. ViewFlare itself never replies.',
  inbox: 'Unread emails for each channel’s contact address.',
  settings:
    'Adding a channel is the next feature to ship: paste its YouTube, TikTok and Instagram links and ViewFlare fetches its name, avatar and videos. Renaming, moving and archiving without losing history follow, with each feature switched on or off per channel.',
}

/** Placeholder for pages planned in the first version but not built yet. */
export function ComingSoonPage({ route }: { route: Route }) {
  return (
    <section
      aria-labelledby="coming-soon-title"
      className="mx-auto flex w-full max-w-3xl flex-col gap-3 rounded-lg border border-border bg-card p-6 sm:p-8"
    >
      <route.icon className="size-6 text-muted-foreground" aria-hidden="true" />
      <h2 id="coming-soon-title" className="text-lg font-semibold">
        {route.label} is not built yet
      </h2>
      <p className="max-w-[60ch] text-pretty text-muted-foreground">{PLANS[route.id]}</p>
    </section>
  )
}
