import { useCallback } from 'react'
import type { Ref } from 'react'
import { ChevronRight } from 'lucide-react'

import { api, type FilterChannel } from '@/lib/api'
import { appHref, cameFrom } from '@/lib/filter'
import { CALENDAR } from '@/lib/routes'
import { useRequest } from '@/lib/use-request'

type Crumb = { label: string; href: string }

/** Where the page sits, in the header. The last step is the page's title. */
function Trail({ crumbs, current, title }: { crumbs: Crumb[]; current: string; title: Ref<HTMLHeadingElement> }) {
  return (
    <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
      <ol className="flex min-w-0 items-center gap-1.5 text-sm">
        {crumbs.map((crumb) => (
          <li key={crumb.href} className="flex min-w-0 items-center gap-1.5">
            <a
              href={crumb.href}
              className="truncate rounded-sm py-2 text-muted-foreground underline underline-offset-4 hover:text-foreground"
            >
              {crumb.label}
            </a>
            <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
          </li>
        ))}
        <li className="min-w-0" aria-current="page">
          <h1 ref={title} tabIndex={-1} className="truncate font-heading text-2xl leading-none font-extrabold uppercase outline-none sm:text-4xl">
            {current}
          </h1>
        </li>
      </ol>
    </nav>
  )
}

export function ChannelBreadcrumb({ channel, title }: { channel?: FilterChannel; title: Ref<HTMLHeadingElement> }) {
  return <Trail title={title} crumbs={[{ label: 'Overview', href: appHref('#/') }]} current={channel?.name ?? 'Channel'} />
}

/** Back to the page the video was opened from (Videos, Inbox or Overview), and to its channel. */
export function VideoBreadcrumb({ id, title }: { id: number; title: Ref<HTMLHeadingElement> }) {
  const load = useCallback((signal: AbortSignal) => api.videos({ video_id: id }, signal), [id])
  const { state } = useRequest(load)
  const video = state.status === 'success' ? state.data.videos[0] : undefined
  const from = cameFrom().split('?')[0]
  const first =
    from === CALENDAR
      ? { label: 'Calendar', href: appHref(cameFrom()) }
      : from === '#/videos'
      ? { label: 'Videos', href: appHref('#/videos') }
      : from === '#/inbox'
        ? { label: 'Inbox', href: appHref('#/inbox') }
        : { label: 'Overview', href: appHref('#/') }
  const channel = video && { label: video.channel_name, href: appHref(`#/channels/${video.channel_id}`) }
  return <Trail title={title} crumbs={channel ? [first, channel] : [first]} current="Video" />
}
