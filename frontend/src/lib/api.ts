// Client for the ViewFlare JSON API served under /api.

export type Health = { status: string; version: string }

export type Platform = 'youtube' | 'tiktok' | 'instagram'

/** An account linked by platform ID; `platform_id` is null until that platform is connected. */
export type Account = {
  id: number
  platform: Platform
  platform_id: string | null
  handle: string | null
  url: string | null
  /** When the account was archived; null while it is active. */
  archived_at: string | null
}

export type Channel = {
  id: number
  name: string
  email_alias: string | null
  description: string | null
  avatar_url: string | null
  banner_url: string | null
  /** When the channel was archived; null while it is active. */
  archived_at: string | null
  accounts: Account[]
}

/** Fields of a channel that Settings can change. Omitted fields stay as they are. */
export type ChannelUpdate = { name?: string; archived?: boolean }

/** Move an account to another channel, or archive and restore it. */
export type AccountUpdate = { channel_id?: number; archived?: boolean }

export type NewChannel = {
  name: string
  email_alias: string
  youtube_url: string
  tiktok_url: string
  instagram_url: string
}

/** A video with its public stats. A count is null when the platform hides it. */
export type Video = {
  id: number
  account_id: number
  platform_id: string
  title: string
  published_at: string
  thumbnail_url: string | null
  url: string
  views: number | null
  /** Null when the creator hides likes. */
  likes: number | null
  /** Null when comments are turned off. */
  comments: number | null
}

/** A YouTube account and the outcome of its last video refresh. */
export type VideoAccount = {
  id: number
  handle: string | null
  url: string | null
  videos_synced_at: string | null
  videos_error: string | null
}

export type ChannelVideos = {
  id: number
  name: string
  avatar_url: string | null
  accounts: VideoAccount[]
  /** Newest first. */
  videos: Video[]
}

export type VideoList = {
  /** YouTube API quota units spent today (Pacific time) out of the daily limit. */
  quota: { used: number; limit: number }
  channels: ChannelVideos[]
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

async function sendJson<T>(method: 'POST' | 'PATCH', path: string, body: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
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
    throw new ApiError(`${method} /api${path} failed with ${response.status}`)
  }
  return data as T
}

export const api = {
  health: (signal?: AbortSignal) => getJson<Health>('/health', signal),
  /** Active channels and accounts; with `includeArchived`, archived ones too. */
  channels: (signal?: AbortSignal, includeArchived = false) =>
    getJson<Channel[]>(includeArchived ? '/channels?include_archived=true' : '/channels', signal),
  createChannel: (channel: NewChannel) => sendJson<Channel>('POST', '/channels', channel),
  updateChannel: (id: number, update: ChannelUpdate) => sendJson<Channel>('PATCH', `/channels/${id}`, update),
  updateAccount: (id: number, update: AccountUpdate) => sendJson<Account>('PATCH', `/accounts/${id}`, update),
  /** Stored videos; reading them spends no API quota. */
  videos: (signal?: AbortSignal) => getJson<VideoList>('/videos', signal),
  /** Fetch every video's stats from YouTube now. */
  refreshVideos: () => sendJson<VideoList>('POST', '/videos/refresh', {}),
}
