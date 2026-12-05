// Client for the ViewFlare JSON API served under /api.

export type Health = { status: string; version: string }

export type Platform = 'youtube' | 'tiktok' | 'instagram'

/** An account linked by platform ID; `platform_id` is null until that platform is connected. */
export type Account = { platform: Platform; platform_id: string | null; handle: string | null; url: string | null }

export type Channel = {
  id: number
  name: string
  email_alias: string | null
  description: string | null
  avatar_url: string | null
  banner_url: string | null
  accounts: Account[]
}

export type NewChannel = {
  name: string
  email_alias: string
  youtube_url: string
  tiktok_url: string
  instagram_url: string
}

/** An error the API ties to one form field, or to the whole request when `field` is null. */
export class ApiError extends Error {
  field: string | null
  constructor(message: string, field: string | null = null) {
    super(message)
    this.field = field
  }
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api${path}`, { signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw new Error(`GET /api${path} failed with ${response.status}`)
  return (await response.json()) as T
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    throw new ApiError("Can't reach the ViewFlare API. Check that it is running, then try again.")
  }
  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail
    if (detail && typeof detail === 'object' && 'message' in detail) {
      const { message, field } = detail as { message: string; field?: string }
      throw new ApiError(message, field ?? null)
    }
    throw new ApiError(`POST /api${path} failed with ${response.status}`)
  }
  return data as T
}

export const api = {
  health: (signal?: AbortSignal) => getJson<Health>('/health', signal),
  channels: (signal?: AbortSignal) => getJson<Channel[]>('/channels', signal),
  createChannel: (channel: NewChannel) => postJson<Channel>('/channels', channel),
}
