// Client for the ViewFlare JSON API served under /api.

export type Health = { status: string; version: string }

export type Channel = { id: number; name: string; email_alias: string | null }

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api${path}`, { signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw new Error(`GET /api${path} failed with ${response.status}`)
  return (await response.json()) as T
}

export const api = {
  health: (signal?: AbortSignal) => getJson<Health>('/health', signal),
  channels: (signal?: AbortSignal) => getJson<Channel[]>('/channels', signal),
}
