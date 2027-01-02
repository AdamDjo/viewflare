import type { Advice } from '@/lib/findings'
import { when } from '@/lib/format'

// Client for the ViewFlare JSON API served under /api.

export type Health = { status: string; version: string }

export type Platform = 'youtube' | 'tiktok' | 'instagram'

/** An account linked by platform ID; `platform_id` is null until that platform is connected. */
export type GoogleState = {
  connected: boolean
  sync_pending?: boolean
  sync_error?: string | null
  reporting_pending?: boolean
  reporting_error?: string | null
  /** Google no longer accepts the connection: connect again. */
  needs_reconnect?: boolean
  /** Access was withdrawn at Google: the private figures are erased on this date. */
  erase_on?: string | null
  /** Why the last Studio fetch failed, if it did. */
  error?: string | null
  synced_at?: string | null
}

export type InstagramState = {
  connected: boolean
  /** The token no longer works: paste a new one. */
  needs_reconnect: boolean
  /** The channel switched its video updates off. */
  paused: boolean
  posts: number
  synced_at: string | null
  error: string | null
}

/** One account a token covers, and the channel that already holds it. */
export type InstagramChoice = { user_id: string; username: string; channel: string | null }

export type InstagramResult = { connected: true; channel: Channel } | { connected: false; choose: InstagramChoice[] }

export type Account = {
  id: number
  /** Google sign-in for Studio metrics; null for platforms other than YouTube. */
  google: GoogleState | null
  /** Only on a connected Instagram account. */
  instagram?: InstagramState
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
  /** The first email address written in the description, to offer as a pre-fill. */
  email_suggestion: string | null
  avatar_url: string | null
  banner_url: string | null
  /** When the channel was archived; null while it is active. */
  archived_at: string | null
  /** Turned off from the side menu: figures are still recorded, nothing is concluded. */
  off: boolean
  accounts: Account[]
  /** Optional features of the channel, by key; a feature nobody switched is on. */
  features: Record<string, boolean>
}

/** An optional feature a channel can switch on or off. */
export type Feature = { key: string; label: string; description: string }

/** Fields of a channel that Settings can change. Omitted fields stay as they are. */
export type ChannelUpdate = { name?: string; email_alias?: string; archived?: boolean }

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
  channel_id: number
  channel_name: string
  platform_id: string
  platform: Platform
  /** Instagram: reel, carousel, post or video. Null on YouTube. */
  media_type: string | null
  title: string
  published_at: string
  thumbnail_url: string | null
  /** The post on its network; null when its address is not known. */
  url: string | null
  /** Null until the next refresh. */
  duration_seconds: number | null
  /** Three minutes or less: the API has no Shorts flag, so length decides. */
  is_short: boolean
  views: number | null
  /** Null when the creator hides likes. */
  likes: number | null
  /** Null when comments are turned off. */
  comments: number | null
  /** Null on a network that does not give them; YouTube gives none of the three. */
  shares: number | null
  saves: number | null
  reach: number | null
  /** Instagram reels only, in seconds. */
  avg_watch_seconds: number | null
  /** Views gained in the 24 hours before the last refresh; null until the history reaches back. */
  views_24h: number | null
  /** The last 24 hours brought at least twice the video's usual daily views. */
  rising: boolean
  /** How it does against the channel's videos of its format; null while the channel is off. */
  verdict: {
    word: string
    reason: string
    needs_look: boolean
    /** The video's figure against the channel's usual; null when there is none to show. */
    number: string | null
    /** What to do next; null when nothing honest follows from the finding. */
    step: string | null
  } | null
  /** Figures from Google (Studio); null until the channel is connected and Google has data. */
  studio: StudioFigures | null
}

export type StudioFigures = {
  /** Click-through rate as a ratio (0.08 is 8%); null until Google has reach data. */
  ctr: number | null
  impressions: number | null
  /** Average time watched per view, in seconds. */
  avg_view_seconds: number | null
  /** Average share of the video watched, in percent (61.5); replays can pass 100. */
  avg_view_percentage: number | null
  subscribers_gained: number | null
}

/** Where viewers leave a video: Google's audience retention curve, with its biggest drop. */
export type RetentionCurve = {
  /** [share of the video elapsed, share of the starting audience still watching], 0 to 1. */
  points: [number, number][]
  /** The largest fall between two points, its first and last 3% left out; null if none. */
  biggest_drop: { at: number; fall: number } | null
  /** Google's rank against videos of a similar length, 0 to 1; 0.5 is typical. */
  relative: number | null
  duration_seconds: number | null
}

/** A channel's state for retention curves, and the curves of the videos asked for. */
export type RetentionChannel = {
  id: number
  name: string
  /** The "Studio metrics" feature of the channel, in Settings. */
  enabled: boolean
  connected: boolean
  needs_reconnect: boolean
  synced_at: string | null
  error: string | null
  /** By video ID. Null: fetched, but Google has no curve yet. Missing: not fetched yet. */
  videos: Record<string, RetentionCurve | null>
}

export type RetentionList = { channels: RetentionChannel[] }

/** The hourly refresh ViewFlare runs on its own. */
export type AutoRefresh = {
  enabled: boolean
  /** Why it is off, when it is. */
  off_reason: string | null
  /** Set when updates should run but have stopped. */
  delay: string | null
  /** `finished_at` and `ok` are null while it runs. */
  last_run: { started_at: string; finished_at: string | null; ok: boolean | null; message: string | null } | null
  next_run_at: string | null
  /** Set while the person's own limit holds YouTube back: when it lifts. */
  paused_until: string | null
  /** Set while the Refresh button must wait: when it works again. */
  refresh_again_at: string | null
}

/** A YouTube account and the outcome of its last video refresh. */
export type VideoAccount = {
  id: number
  platform: Platform
  handle: string | null
  url: string | null
  video_count: number
  videos_synced_at: string | null
  videos_error: string | null
  google: GoogleState
}

export type VideoChannel = {
  id: number
  name: string
  avatar_url: string | null
  accounts: VideoAccount[]
}

/** One line of the Today list. */
export type TodayItem = {
  kind: 'rising' | 'sinking' | 'launch' | 'launch_above' | 'launch_below' | 'comments' | 'problem'
  title: string
  detail: string
  channel: string | null
  channel_id: number | null
  thumbnail_url: string | null
  href: string
  action: { label: string; href: string }
}

export type VerdictWord =
  | 'Growing'
  | 'Steady'
  | 'Slowing'
  | 'Slowing lately'
  | 'No new video'
  | 'Mostly one video'
  | 'Quiet'
  | 'Too early'
  | 'No YouTube'

/** A channel on the Summary tab. A figure the history cannot support yet is null. */
export type ChannelSummary = {
  id: number
  name: string
  avatar_url: string | null
  /** Where the figures come from; null without a YouTube account. */
  source: 'google' | 'public' | null
  /** The last day (YYYY-MM-DD) Google's figures cover; null for public figures. */
  through: string | null
  /** Views gained over the filter's period. */
  views: number | null
  /** False when the public history starts inside the period. */
  views_complete: boolean
  /** Against the period of equal length before; null when that cannot be compared. */
  change: number | null
  /** Subscribers gained minus lost; known only with a Google connection. */
  net_subscribers: number | null
  /** Null while the channel is off. */
  verdict: { word: VerdictWord; reason: string } | null
  off: boolean
  /** [YYYY-MM-DD, views gained that day]. */
  daily_views: [string, number][]
  /** The video of the moment. */
  video: MomentVideo | null
  publishing_time: PublishingTime | null
  subscribers: number | null
  /** Unread emails sent to the channel's alias; null when unknown or turned off. */
  unread_emails: number | null
  /** Instagram and TikTok, each on its own; only those with posts. */
  networks: NetworkSummary[]
}

export type Metric = 'views' | 'likes' | 'comments' | 'shares' | 'saves'

/** What the posts of one network gained over the period. */
export type NetworkSummary = {
  network: Exclude<Platform, 'youtube'>
  /** Published in the period. */
  posts: number
  /** A metric the network never gave is missing; null when the history is too short. */
  figures: Partial<Record<Metric, number | null>>
  /** The history starts inside the period. */
  partial: boolean
  daily_views: [string, number][]
  updated_at: string
}

/** The one video to look at, and why. */
export type MomentVideo = {
  video_id: number
  channel_id: number
  title: string
  thumbnail_url: string | null
  reason: string
}

export type PublishingTime =
  | { status: 'insufficient_history' | 'no_clear_window' }
  | {
      status: 'recommended'
      start_hour: number
      end_hour: number
      format: 'shorts' | 'long'
      views: number
      launches: number
      other_views: number
      other_launches: number
    }

/** A channel of the shared filter. */
/** A network Settings can turn on or off for the whole app. */
export type NetworkState = { id: Platform; on: boolean }

export type FilterChannel = {
  id: number
  name: string
  avatar_url: string | null
  /** The Today list has something to do for it. */
  needs_look: boolean
  off: boolean
  /** The networks with something to show, YouTube first. */
  networks: Platform[]
}

export type Overview = {
  updated_at: string | null
  next_run_at: string | null
  youtube_accounts: number
  /** Channels missing from `channels` because they are off. */
  channels_off: number
  today: TodayItem[]
  /** The video of the moment among the channels shown. */
  moment: MomentVideo | null
  /** The clearest rise and problem among all channels; null for a single channel. */
  highlights: Highlights | null
  /** Those needing attention first. */
  channels: ChannelSummary[]
}

/** One conclusion about one step of one channel, against its own days before. */
export type Highlight = {
  channel_id: number
  channel: string
  format: 'long' | 'shorts' | null
  /** What moved and by how much. */
  title: string
  /** The figures behind it, ready to read. */
  figures: string
  step: string | null
  video_id: number | null
  video_title: string | null
}

export type Highlights = {
  /** Whether any step of any channel could be compared. */
  compared: boolean
  works: Highlight | null
  fix: Highlight | null
}

export type VideoDiagnosis = {
  kind: 'reach' | 'clicks' | 'watch'
  action: boolean
  title: string
  url: string
  video_id: number
  value: number
  typical: number
  peers: number
  format: 'shorts' | 'long'
}

export type InsightFinding = VideoDiagnosis | {
  kind: 'best'
  common: string | null
  /** The channel publishes both Shorts and long videos. */
  mixed: boolean
  videos: { title: string; url: string; video_id: number; score: number }[]
}

export type InsightChannel = {
  id: number
  name: string
  avatar_url: string | null
  state: 'growing' | 'early' | 'watch'
  studio_state: 'ready' | 'no_youtube' | 'off' | 'connect' | 'studio_off' | 'partial'
  findings: InsightFinding[]
}

/** A comment the channel owner has not replied to. */
export type CommentToAnswer = {
  id: string
  author: string
  text: string
  published_at: string
  likes: number
  /** Looks like a question: a question mark, or a question word first. */
  is_question: boolean
  /** The network it was written on. */
  network: Platform
  /** Null when the video is not stored (any more). */
  video_id: number | null
  video_title: string
  /** The video's comments in YouTube Studio, where the reply is written. ViewFlare never replies. */
  url: string
}

/** A channel with its comments to answer, questions first. */
export type CommentChannel = {
  id: number
  name: string
  avatar_url: string | null
  /** False when the channel switched "Comments to answer" off in Settings. */
  enabled: boolean
  synced_at: string | null
  error: string | null
  total: number
  questions: number
  comments: CommentToAnswer[]
}

export type CommentList = { channels: CommentChannel[] }

/** A channel on the Emails tab: why its emails are not read, and how many are unread. */
export type InboxChannel = {
  id: number
  name: string
  avatar_url: string | null
  state: 'ok' | 'no_address' | 'off'
  /** Null when unknown. */
  unread: number | null
}

/** An unread email: its headers only. The text comes from a stranger. */
export type Email = { channel_id: number; sender: string; subject: string; date: string | null }

export type Inbox = {
  state: 'ok' | 'not_set_up' | 'error'
  error: string | null
  channels: InboxChannel[]
  /** The newest of each channel, newest first. */
  emails: Email[]
}

/** What waits for an answer; null when not known. */
export type InboxCounts = { comments: number | null; emails: number | null }

/** One YouTube search that brought viewers, with the views it brought. */
export type SearchTerm = { term: string; views: number }

/** A channel's top search terms and each video's, most views first; empty until Google has data. */
export type SearchTermChannel = {
  id: number
  name: string
  /** The "Search terms" feature of the channel, in Settings. */
  enabled: boolean
  connected: boolean
  needs_reconnect: boolean
  synced_at: string | null
  error: string | null
  /** The channel's terms cover this many last days; a video's cover its whole life. */
  days: number
  total: SearchTerm[]
  /** By video ID (as a string, JSON keys are). A video without data is missing. */
  videos: Record<string, SearchTerm[]>
}

export type SearchTermList = { channels: SearchTermChannel[] }

/** Click-through rate before and after a change, over the same number of days on each side. */
export type ChangeCtr = {
  /** `no_studio`: the channel has no Studio metrics; `not_enough_data`: a side has no days yet. */
  status: 'ok' | 'not_enough_data' | 'no_studio'
  before: number | null
  after: number | null
  days: number
}

/** A title or thumbnail change seen by the hourly update. For a thumbnail, the values are image addresses. */
export type VideoChange = {
  id: number
  field: 'title' | 'thumbnail'
  old_value: string
  new_value: string
  detected_at: string
  video_id: number
  video_title: string
  video_url: string
  ctr: ChangeCtr
}

/** A channel with its latest changes; channels without any are left out. */
export type ChangeChannel = { id: number; name: string; changes: VideoChange[] }

export type ChangeList = { channels: ChangeChannel[] }

/** Where views come from, in plain groups; Google's own codes are grouped by the API. */
export type TrafficSourceKey =
  | 'search'
  | 'suggested'
  | 'shorts'
  | 'browse'
  | 'external'
  | 'channel'
  | 'playlists'
  | 'other'

/** Views from one source over the whole life of a video (or of the channel). */
export type TrafficSource = { source: TrafficSourceKey; label: string; views: number }

/** A channel's split and each of its videos' split, most views first; empty until Google has data. */
export type TrafficChannel = {
  id: number
  name: string
  /** The "Traffic sources" feature of the channel, in Settings. */
  enabled: boolean
  connected: boolean
  needs_reconnect: boolean
  synced_at: string | null
  error: string | null
  total: TrafficSource[]
  /** By video ID (as a string, JSON keys are). A video without data is missing. */
  videos: Record<string, TrafficSource[]>
}

export type TrafficList = { channels: TrafficChannel[] }

export type VideoSort =
  | 'published'
  | 'views'
  | 'views_24h'
  | 'ctr'
  | 'watched'
  | 'likes'
  | 'comments'
  | 'shares'
  | 'saves'
  | 'subs'

/** The chips above the table; `all` is none pressed. */
export type VideoShow = 'all' | 'look' | 'rising' | 'short' | 'long'

/** Impressions, clicks and click-through rate (a ratio) of one traffic source. */
export type Reach = { impressions: number; clicks: number; ctr: number | null }

/** A video's reach by source, under the group of its format. */
export type VideoReach = Record<'long' | 'shorts' | 'unknown', Reach & { sources: (Reach & { source: string; label: string })[] }>

/** Filters, sort and page of the Videos table. Omitted fields use the API's defaults. */
export type VideoQuery = {
  channel_id?: number
  video_id?: number
  /** Left out, every network, listed by date only. */
  network?: Platform
  q?: string
  period?: 'all' | '7d' | '28d' | '90d'
  show?: VideoShow
  sort?: VideoSort
  order?: 'desc' | 'asc'
  page?: number
}

export type VideoList = {
  /** YouTube API quota units spent today (Pacific time) out of the daily limit; null for a guest. */
  quota: { used: number; limit: number } | null
  auto_refresh: AutoRefresh
  /** Every channel with something to list, whatever the filters. */
  channels: VideoChannel[]
  /** The networks of the posts listed, before the search, period and chips. */
  networks: Platform[]
  /** One page of videos matching the filters. */
  videos: Video[]
  total: number
  /** How many videos each chip keeps, with the same channel, period and search. */
  chips: Record<Exclude<VideoShow, 'all'>, number>
  /** Whether any video of this channel, period and search has a 24-hour figure. */
  has_24h: boolean
  page: number
  per_page: number
}

/** One video published or scheduled, on the release calendar. */
export type Release = {
  /** The video's page; null while it is scheduled. */
  id: number | null
  channel_id: number
  channel_name: string
  network: Platform
  title: string
  /** When it was or will be published. */
  at: string
  thumbnail_url: string | null
  duration_seconds: number | null
  /** Views so far; null while it is scheduled, or when the network gave none. */
  views: number | null
  scheduled: boolean
  /** Other channels releasing close to it on the same network. */
  close_to: string[]
}

export type Calendar = {
  releases: Release[]
  /** The networks of the accounts on the calendar. */
  networks: Platform[]
  /** Channels whose scheduled videos need Google. */
  not_connected: string[]
  /** Channels whose last refresh failed. */
  failed: string[]
}

function videoParams(query: object): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== '') params.set(key, String(value))
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

export type ConnectionState = 'not_set_up' | 'ready' | 'error'

/** `env`: set in the .env file, read-only here. `app`: saved from Settings. */
export type ConnectionSource = 'env' | 'app' | null

/** State of Google and the mailbox. Secrets never come back: only whether one is set. */
export type Connections = {
  /** False for a guest: the server's Google, YouTube and mailbox settings are the owner's. */
  server: boolean
  google: {
    state: ConnectionState
    source: ConnectionSource
    error: string | null
    client_id: string
    secret_set: boolean
    /** The exact address to add as the OAuth client's authorized redirect URI. */
    redirect_uri: string
  }
  /** The YouTube Data API key; its value never comes back. */
  youtube: { state: ConnectionState; source: ConnectionSource; error: string | null; key_set: boolean }
  /** Active channels with a YouTube account, and whether each is signed in to Google. */
  channels: { id: number; name: string; connected: boolean; needs_reconnect: boolean }[]
  /** Progress of the setup assistant. */
  setup: {
    steps: { id: 'apis' | 'youtube' | 'google' | 'channels'; done: boolean }[]
    done: number
    total: number
    /** True on a first launch: the assistant opens by itself. */
    nothing_set_up: boolean
    minutes: number
  }
  mailbox: {
    state: ConnectionState
    source: ConnectionSource
    error: string | null
    user: string
    host: string
    port: number
    password_set: boolean
    /** A password saved from Settings: leaving the field empty keeps it. */
    stored_password: boolean
  }
  /** The daily summary on Discord. The webhook URL never comes back: only whether one is set. */
  discord: {
    state: ConnectionState
    source: ConnectionSource
    error: string | null
    /** HH:MM on the clock of the computer running ViewFlare. */
    time: string
    url_set: boolean
    last_sent_at: string | null
  }
}

/** Today's summary, the same text Discord gets. */
export type Summary = { text: string }

export function toApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(caught instanceof Error ? caught.message : String(caught))
}

export type MailboxLogin = { user: string; password: string; host: string; port: number }

/** An error the API ties to one form field, or to the whole request when `field` is null. */
export class ApiError extends Error {
  field: string | null
  /** For a limit reached: when it lifts. The message already says it. */
  until: string | null
  constructor(message: string, field: string | null = null, until: string | null = null) {
    super(message)
    this.field = field
    this.until = until
  }
}

/** A figure of the last days, and its change on the same number of days before when that means something. */
export type GrowthCell = {
  value: number | null
  previous: number | null
  /** A percentage, only where one is honest; null shows the two figures alone. */
  change: number | null
  /** `previous` is what the channel usually does, not the period before. */
  usual: boolean
  /** The format's part of all views. */
  share?: number | null
  clicks?: number | null
}

export type GrowthFormat = 'long' | 'shorts'
export type GrowthStep = 'shown' | 'clicked' | 'views' | 'watched'

export type Funnel = {
  formats: GrowthFormat[]
  steps: Record<GrowthStep, Record<GrowthFormat, GrowthCell>>
  subscribers: GrowthCell
  weakest: { step: GrowthStep | 'subscribers'; format: GrowthFormat | null } | null
  /** Null while the channel is off. */
  summary: string | null
  notes: string[]
}

export type GrowthSources =
  | { enabled: false }
  | {
      enabled: true
      long: TrafficSource[]
      shorts: TrafficSource[]
      reach: VideoReach | null
      reach_through: string | null
      reach_note: string | null
    }

export type GrowthChannel = {
  id: number
  name: string
  avatar_url: string | null
  state: 'ready' | 'no_youtube' | 'off' | 'connect' | 'waiting'
  reconnect: boolean
  off: boolean
  funnel: Funnel | null
  actions: Advice[]
  sources: GrowthSources | null
}

export type Range = { low: number; high: number }
export type TypedRpm = { currency: string; video: Range | null; short: Range | null }
export type RpmUpdate = { currency: string } & Record<'video' | 'short', { low: string; high: string }>

export type MoneyLine = {
  format: 'video' | 'short' | 'live' | 'all' | (string & {})
  views: number
  /** Real revenue; null for an estimate. */
  revenue: number | null
  low: number | null
  high: number | null
  rpm_low: number | null
  rpm_high: number | null
  currency: string | null
  source: 'google' | 'channel' | 'typed' | null
  source_name: string | null
}

export type PartnerGoal = { value: number | null; target: number }

export type PartnerTier = {
  key: 'early' | 'full'
  goals: { subscribers: PartnerGoal; hours: PartnerGoal; shorts: PartnerGoal; uploads?: PartnerGoal }
  reached: boolean
  date: string | null
  source: string
}

export type MoneyChannel = {
  id: number
  name: string
  avatar_url: string | null
  off: boolean
  state: 'ok' | 'feature_off' | 'no_youtube' | 'studio_off' | 'connect' | 'waiting'
  through: string | null
  since: string | null
  access: 'none' | 'off' | 'on' | 'lost'
  error: string | null
  /** True once Google has sent revenue; null when ViewFlare cannot know. */
  monetized: true | null
  lines: MoneyLine[]
  total:
    | { kind: 'real'; revenue: number; currency: string }
    | { kind: 'estimate'; low: number; high: number; currency: string }
    | null
  partner: {
    tiers: PartnerTier[]
    change: { on: string; hours: number; shorts: number; source: string } | null
  } | null
}

/** Who is signed in. In local mode there are no accounts and nobody signs in. */
export type Session = {
  accounts: boolean
  user: { email: string; name: string | null; is_owner: boolean } | null
  /** Present, and true, when the public pages are on. */
  public_pages?: boolean
}

export type Invitation = { id: number; created_at: string; expires_at: string }

export type InvitationList = { invitations: Invitation[] }

export type Person = {
  id: number
  email: string
  name: string | null
  /** Only for a removed guest: when their data is erased. */
  erased_at: string | null
  /** Their own limits; null is the default. */
  channels: number | null
  units: number | null
}

/** YouTube channels and daily YouTube units a guest gets. */
export type Limits = { channels: number; units: number }
export type OwnLimits = { channels: number | null; units: number | null }

/** Whether news by email is wanted, and when that was chosen. Nothing is sent yet. */
export type News = { on: boolean; chosen_at: string | null }

/** Something ViewFlare erased, without saying whose. */
export type Erasure = {
  kind: 'account' | 'guest' | 'sign_in' | 'figures'
  outcome: 'erased' | 'revoked' | 'gave_up'
  happened_at: string
}

/** `news` is null in local mode; only the owner is told of erasures. */
export type MyAccount = { news: News | null; erasures: Erasure[] }

export type UpdateRun = {
  started_at: string
  seconds: number | null
  result: 'ok' | 'failed' | 'interrupted' | 'running'
  updated: number
  failed: number
}

/** The automatic updates, for the owner of the server: no figure and no channel. */
export type Updates = {
  auto_refresh: boolean
  alive: boolean
  seen_at: string | null
  run: UpdateRun | null
  next_run_at: string | null
  problems: { who: string; problem: string; since: string }[]
  pending_erasures: { kind: 'guest' | 'sign_in' | 'figures'; count: number; by: string }[]
  erasures: Erasure[]
  /** Today's YouTube units; null without accounts, where there is nobody to share them with. */
  usage: {
    used: number
    budget: number
    resets_at: string
    /** `limit` is null for the owner. */
    people: { who: string; used: number; limit: number | null }[]
  } | null
}

const SIGNED_OUT = 'viewflare:signed-out'

/** Any request may find the session ended; the sign-in screen listens. */
function checkSignedIn(response: Response) {
  if (response.status === 401) window.dispatchEvent(new Event(SIGNED_OUT))
}

export function onSignedOut(listener: () => void): () => void {
  window.addEventListener(SIGNED_OUT, listener)
  return () => window.removeEventListener(SIGNED_OUT, listener)
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api${path}`, { signal, headers: { Accept: 'application/json' } })
  checkSignedIn(response)
  if (!response.ok) throw new Error(`GET /api${path} failed with ${response.status}`)
  return (await response.json()) as T
}

async function sendJson<T>(
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  body: unknown,
  /** Send `body` (a string) as it is, instead of encoding it as JSON. */
  rawText = false,
): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: rawText ? (body as string) : JSON.stringify(body),
    })
  } catch {
    throw new ApiError("Can't reach the ViewFlare API. Check that it is running, then try again.")
  }
  checkSignedIn(response)
  const data: unknown = response.status === 204 ? null : await response.json().catch(() => null)
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail
    if (detail && typeof detail === 'object' && 'message' in detail) {
      const { message, field, until } = detail as { message: string; field?: string; until?: string | null }
      // The server does not know the person's time zone: the time it lifts is added here.
      throw new ApiError(until ? `${message} Try again ${when(until)}.` : message, field ?? null, until ?? null)
    }
    throw new ApiError(`${method} /api${path} failed with ${response.status}`)
  }
  return data as T
}

export const api = {
  session: (signal?: AbortSignal) => getJson<Session>('/auth/session', signal),
  /** Start signing in: the Google address to send the browser to. */
  startSignIn: (invitation: string | null) => sendJson<{ url: string }>('POST', '/auth/google/start', { invitation }),
  signOut: () => sendJson<null>('POST', '/auth/sign-out', {}),
  myAccount: (signal?: AbortSignal) => getJson<MyAccount>('/account', signal),
  chooseNews: (on: boolean) => sendJson<News>('PUT', '/account/news', { on }),
  signOutEverywhere: () => sendJson<null>('POST', '/account/sign-out-everywhere', {}),
  deleteAccount: (confirm: string) => sendJson<null>('POST', '/account/delete', { confirm }),
  /** The file with everything the person has, and the name to save it under. */
  exportData: async (): Promise<{ file: Blob; name: string }> => {
    let response: Response
    try {
      response = await fetch('/api/account/export', { method: 'POST' })
    } catch {
      throw new ApiError("Can't reach the ViewFlare API. Check that it is running, then try again.")
    }
    checkSignedIn(response)
    if (!response.ok) {
      const data = (await response.json().catch(() => null)) as { detail?: { message?: string } } | null
      throw new ApiError(data?.detail?.message ?? 'The export failed. Try again.')
    }
    const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1]
    return { file: await response.blob(), name: name ?? 'viewflare-export.json' }
  },
  invitations: (signal?: AbortSignal) => getJson<InvitationList>('/invitations', signal),
  /** The link is only given here, once. */
  people: (signal?: AbortSignal) => getJson<{ people: Person[]; defaults: Limits }>('/people', signal),
  saveDefaultLimits: (limits: Limits) => sendJson<Limits>('PUT', '/limits', limits),
  savePersonLimits: (id: number, limits: OwnLimits) => sendJson<{ saved: true }>('PUT', `/people/${id}/limits`, limits),
  removePerson: (id: number) => sendJson<{ removed: true }>('DELETE', `/people/${id}`, {}),
  createInvitation: () => sendJson<{ link: string }>('POST', '/invitations', {}),
  revokeInvitation: (id: number) => sendJson<{ revoked: true }>('DELETE', `/invitations/${id}`, {}),
  health: (signal?: AbortSignal) => getJson<Health>('/health', signal),
  updates: (signal?: AbortSignal) => getJson<Updates>('/updates', signal),
  /** Active channels and accounts; with `includeArchived`, archived ones too. */
  channels: (signal?: AbortSignal, includeArchived = false) =>
    getJson<Channel[]>(includeArchived ? '/channels?include_archived=true' : '/channels', signal),
  overview: (channelId: number | undefined, period: number, signal?: AbortSignal) =>
    getJson<Overview>(`/overview?period=${period}${channelId ? `&channel_id=${channelId}` : ''}`, signal),
  filterChannels: (signal?: AbortSignal) => getJson<FilterChannel[]>('/filter-channels', signal),
  growth: (channelId: number | undefined, period: number, signal?: AbortSignal) => {
    const channel = channelId === undefined ? '' : `&channel_id=${channelId}`
    return getJson<{ channels: GrowthChannel[] }>(`/growth?period=${period}${channel}`, signal)
  },
  money: (channelId: number | undefined, period: number, signal?: AbortSignal) => {
    const channel = channelId === undefined ? '' : `&channel_id=${channelId}`
    return getJson<{ channels: MoneyChannel[] }>(`/money?period=${period}${channel}`, signal)
  },
  rpm: (channelId: number, signal?: AbortSignal) => getJson<TypedRpm>(`/channels/${channelId}/rpm`, signal),
  saveRpm: (channelId: number, update: RpmUpdate) => sendJson<TypedRpm>('PUT', `/channels/${channelId}/rpm`, update),
  /** Ask Google for read-only revenue access for one channel: the address to send the browser to. */
  connectRevenue: (channelId: number) => sendJson<{ url: string }>('POST', `/channels/${channelId}/revenue/connect`, {}),
  insights: (signal?: AbortSignal) => getJson<{ channels: InsightChannel[] }>('/insights', signal),
  createChannel: (channel: NewChannel) => sendJson<Channel>('POST', '/channels', channel),
  updateChannel: (id: number, update: ChannelUpdate) => sendJson<Channel>('PATCH', `/channels/${id}`, update),
  /** Turn a channel on or off; its figures are recorded either way. */
  networks: (signal?: AbortSignal) => getJson<NetworkState[]>('/networks', signal),
  /** Turn a network on or off for the whole app; nothing is deleted. */
  switchNetwork: (id: Platform, on: boolean) => sendJson<NetworkState[]>('PUT', `/networks/${id}`, { on }),
  switchChannel: (id: number, on: boolean) => sendJson<Channel>('PUT', `/channels/${id}/switch`, { on }),
  /** Every optional feature, as the API knows them. */
  features: (signal?: AbortSignal) => getJson<Feature[]>('/features', signal),
  /** Switch features on or off for a channel; returns the state of all of them. */
  updateFeatures: (id: number, features: Record<string, boolean>) =>
    sendJson<Record<string, boolean>>('PATCH', `/channels/${id}/features`, { features }),
  /** Start Google sign-in for a channel: the address to send the browser to. */
  connectGoogle: (channelId: number) => sendJson<{ url: string }>('POST', `/channels/${channelId}/google/connect`, {}),
  /** Forget a channel's Google connection and the Studio figures it fetched. */
  /** Start Google sign-in to add a channel: the address to send the browser to. */
  connectGoogleNew: () => sendJson<{ url: string }>('POST', '/google/connect', {}),
  disconnectGoogle: (channelId: number) => sendJson<{ connected: false }>('DELETE', `/channels/${channelId}/google`, {}),
  /** Without a `channelId`, the channel is created with the account. */
  connectInstagram: (channelId: number | undefined, token: string, user_id?: string) => {
    const path = channelId === undefined ? '/channels/instagram' : `/channels/${channelId}/instagram`
    return sendJson<InstagramResult>('POST', path, { token, user_id })
  },
  /** Add a YouTube account to a channel from its link (public stats only). */
  addYouTube: (channelId: number, youtube_url: string) =>
    sendJson<Channel>('POST', `/channels/${channelId}/youtube`, { youtube_url }),
  /** Forget an Instagram token; the posts and their history stay. */
  disconnectInstagram: (accountId: number) =>
    sendJson<{ connected: false }>('DELETE', `/accounts/${accountId}/instagram`, {}),
  updateAccount: (id: number, update: AccountUpdate) => sendJson<Account>('PATCH', `/accounts/${id}`, update),
  /** Retention curves of the given videos; reading them spends no API quota. */
  retention: (videoIds: number[], signal?: AbortSignal) =>
    getJson<RetentionList>(`/retention?${videoIds.map((id) => `video_id=${id}`).join('&')}`, signal),
  /** Comments to answer; reading them spends no API quota. */
  comments: (signal?: AbortSignal, videoId?: number) =>
    getJson<CommentList>(videoId ? `/comments?video_id=${videoId}` : '/comments', signal),
  /** Unread emails, read from the mailbox without marking anything. */
  emails: (signal?: AbortSignal) => getJson<Inbox>('/emails', signal),
  inboxCounts: (signal?: AbortSignal) => getJson<InboxCounts>('/inbox-counts', signal),
  /** Latest title and thumbnail changes; reading them spends no API quota. */
  changes: (signal?: AbortSignal, videoId?: number) =>
    getJson<ChangeList>(videoId ? `/changes?video_id=${videoId}` : '/changes', signal),
  /** Click-through rate of a video by source; reading it spends no API quota. */
  reach: (videoId: number, signal?: AbortSignal) => getJson<VideoReach>(`/videos/${videoId}/reach`, signal),
  /** Where views come from, per channel and per video; reading it spends no API quota. */
  traffic: (signal?: AbortSignal) => getJson<TrafficList>('/traffic', signal),
  /** Stored videos; reading them spends no API quota. */
  videos: (query: VideoQuery, signal?: AbortSignal) => getJson<VideoList>(`/videos${videoParams(query)}`, signal),
  /** Releases between two moments; reading them spends no API quota. */
  calendar: (
    query: { start: string; end: string; channel_id?: number; network?: Platform },
    signal?: AbortSignal,
  ) => getJson<Calendar>(`/calendar${videoParams(query)}`, signal),
  connections: (signal?: AbortSignal) => getJson<Connections>('/connections', signal),
  /** Save the Google OAuth client from its two values. */
  saveGoogleClient: (client_id: string, client_secret: string) =>
    sendJson<Connections>('PUT', '/connections/google', { client_id, client_secret }),
  /** Save the Google OAuth client from the text of the file downloaded from Google. */
  saveGoogleFile: (text: string) => sendJson<Connections>('POST', '/connections/google/file', text, true),
  forgetGoogle: () => sendJson<Connections>('DELETE', '/connections/google', {}),
  /** Sign in to the mailbox read-only to test it, and save it when that works. */
  saveMailbox: (login: MailboxLogin) => sendJson<Connections>('POST', '/connections/mailbox', login),
  /** Test a YouTube key with one cheap call, and save it when it works. */
  saveYouTubeKey: (api_key: string) => sendJson<Connections>('PUT', '/connections/youtube', { api_key }),
  forgetYouTubeKey: () => sendJson<Connections>('DELETE', '/connections/youtube', {}),
  /** Step 1 of the assistant: the user turned the Google APIs on. */
  apisEnabled: () => sendJson<Connections>('POST', '/connections/setup/apis', {}),
  forgetMailbox: () => sendJson<Connections>('DELETE', '/connections/mailbox', {}),
  /** Save the webhook (blank keeps the saved one) and the time of the summary. Sends nothing. */
  saveDiscord: (webhook_url: string, time: string) =>
    sendJson<Connections>('PUT', '/connections/discord', { webhook_url, time }),
  forgetDiscord: () => sendJson<Connections>('DELETE', '/connections/discord', {}),
  /** Send today's summary now, marked as a test, to the typed webhook or the saved one. */
  testDiscord: (webhook_url = '') => sendJson<{ sent: boolean }>('POST', '/connections/discord/test', { webhook_url }),
  /** The YouTube searches that bring viewers; reading them spends no API quota. */
  searchTerms: (signal?: AbortSignal) => getJson<SearchTermList>('/search-terms', signal),
  summary: (signal?: AbortSignal) => getJson<Summary>('/summary', signal),
  /** Fetch every video's stats from YouTube now. */
  refreshVideos: () => sendJson<VideoList>('POST', '/videos/refresh', {}),
}
