import { createContext, useContext, useEffect } from 'react'

import type { Channel, FilterChannel, Platform } from '@/lib/api'

export const hasYouTube = (channel: Channel) =>
  channel.accounts.some((a) => a.platform === 'youtube' && a.platform_id !== null && !a.archived_at)

export const instagramConnected = (channel: Channel) =>
  channel.accounts.some((a) => a.platform === 'instagram' && a.instagram && !a.archived_at)

/** The networks turned off in Settings, for the whole app. */
export const OffNetworks = createContext<ReadonlySet<Platform>>(new Set())

/** Whether a network is in use. One that is off shows nowhere outside Settings. */
export function useNetworkOn() {
  const off = useContext(OffNetworks)
  return (network: Platform) => !off.has(network)
}

/** Whether a network is left that this channel could be given. */
export const canAddNetwork = (channel: Channel, on: (network: Platform) => boolean) =>
  (on('youtube') && !hasYouTube(channel)) || (on('instagram') && !instagramConnected(channel))

/** Look again while a newly connected Instagram account fetches its first posts. */
export function usePendingInstagram(channels: Channel[], refresh: () => void) {
  const pending = channels.some((c) =>
    c.accounts.some((a) => a.instagram && !a.instagram.synced_at && !a.instagram.error && !a.instagram.needs_reconnect && !a.instagram.paused),
  )
  useEffect(() => {
    if (!pending) return
    const timer = setInterval(refresh, 5000)
    return () => clearInterval(timer)
  }, [pending, refresh])
}

const ORDER: Platform[] = ['youtube', 'instagram', 'tiktok']

/** The networks with something to show for the chosen channel, or for all the active ones. */
export function networksOf(channels: FilterChannel[], channel: number | undefined): Platform[] {
  const chosen = channels.filter((item) => (channel === undefined ? !item.off : item.id === channel))
  return ORDER.filter((network) => chosen.some((item) => item.networks.includes(network)))
}
