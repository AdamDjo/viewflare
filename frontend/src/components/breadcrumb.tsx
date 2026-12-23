import { useCallback } from 'react'
import type { Ref } from 'react'
import { ChevronRight } from 'lucide-react'

import { api, type FilterChannel } from '@/lib/api'
import { appHref, cameFrom } from '@/lib/filter'
import { useRequest } from '@/lib/use-request'

type Crumb = { label: string; href: string }

/**
 * Where the page sits, in the header. The last step is the page's title. On a phone it takes a
 * line of its own, so the steps are not cut short.
 */
function Trail({ crumbs, current, title }: { crumbs: Crumb[]; current: string; title: Ref<HTMLHeadingElement> }) {
  return (
    <nav aria-label="Breadcrumb" className="order-last w-full min-w-0 sm:order-none sm:w-auto sm:flex-1">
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
          <h1 ref={title} tabIndex={-1} className="truncate font-semibold outline-none">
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

/** Back to the list the video was opened from, Videos or Overview, and to its channel. */
export function VideoBreadcrumb({ id, title }: { id: number; title: Ref<HTMLHeadingElement> }) {
  const load = useCallback((signal: AbortSignal) => api.videos({ video_id: id }, signal), [id])
  const { state } = useRequest(load)
  const video = state.status === 'success' ? state.data.videos[0] : undefined
  const fromVideos = /^#\/videos(\?|$)/.test(cameFrom())
  const first = fromVideos ? { label: 'Videos', href: appHref('#/videos') } : { label: 'Overview', href: appHref('#/') }
  const channel = video && { label: video.channel_name, href: appHref(`#/channels/${video.channel_id}`) }
  return <Trail title={title} crumbs={channel ? [first, channel] : [first]} current="Video" />
}
