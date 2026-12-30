import { useCallback, useEffect, type ReactNode } from 'react'

import { CommentRow, RowChannelName } from '@/components/comment-row'
import { PageTabs } from '@/components/page-tabs'
import { Skeleton } from '@/components/ui/skeleton'
import { api, type CommentChannel, type Inbox, type InboxChannel, type Platform } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { dates } from '@/lib/format'
import { useNetworkOn } from '@/lib/networks'
import { useIsGuest } from '@/lib/session'
import { announceInboxRead } from '@/lib/setup-events'
import { useRequest, type RequestState } from '@/lib/use-request'
import { ApiError } from '@/pages/overview'

// The page reloads this often, so automatic refreshes show up without a click.
const RELOAD_MS = 60_000
const CONNECTIONS = '#/settings?section=connections'

const names = (channels: { name: string }[]) => new Intl.ListFormat('en').format(channels.map((channel) => channel.name))

/** Who is waiting for an answer: comments, and unread emails, across the chosen channels. */
export function InboxPage({ channel: only, network }: { channel?: number; network?: Platform }) {
  const loadComments = useCallback((signal: AbortSignal) => api.comments(signal), [])
  // A guest has no emails: the mailbox is the owner's.
  const guest = useIsGuest()
  const loadEmails = useCallback((signal: AbortSignal) => (guest ? Promise.resolve(null) : api.emails(signal)), [guest])
  const comments = useRequest(loadComments, RELOAD_MS)
  const emails = useRequest(loadEmails, RELOAD_MS)
  // Reading the mailbox also refreshes the stored counts, which the menu shows.
  useEffect(() => {
    if (emails.state.status === 'success') announceInboxRead()
  }, [emails.state])

  const chosen = <T extends { id: number }>(channels: T[]) => channels.filter((c) => only === undefined || c.id === only)
  const commentCount =
    comments.state.status === 'success'
      ? chosen(comments.state.data.channels).reduce((sum, c) => sum + c.total, 0)
      : undefined
  const emailCount =
    emails.state.status === 'success' && emails.state.data
      ? chosen(emails.state.data.channels).reduce((sum, c) => sum + (c.unread ?? 0), 0)
      : undefined

  // Only YouTube comments are read.
  const noComments = !useNetworkOn()('youtube') || (network !== undefined && network !== 'youtube')

  const emailList = (
    <Loaded state={emails.state} retry={emails.reload}>
      {(data) => data && <Emails data={data} channels={chosen(data.channels)} all={only === undefined} />}
    </Loaded>
  )
  // One section needs no tab.
  if (guest) {
    if (noComments) return <Empty>No comments here: only YouTube comments are read.</Empty>
    return (
      <Loaded state={comments.state} retry={comments.reload}>
        {(data) => (
          <div className="flex flex-col gap-4">
            <Comments channels={chosen(data.channels)} all={only === undefined} />
          </div>
        )}
      </Loaded>
    )
  }
  if (noComments) return <div className="flex flex-col gap-4">{emailList}</div>

  return (
    <PageTabs
      label="Waiting for an answer"
      tabs={[
        {
          id: 'comments',
          label: 'Comments',
          count: commentCount,
          content: (
            <Loaded state={comments.state} retry={comments.reload}>
              {(data) => <Comments channels={chosen(data.channels)} all={only === undefined} />}
            </Loaded>
          ),
        },
        {
          id: 'emails',
          label: 'Emails',
          count: emailCount,
          content: emailList,
        },
      ]}
    />
  )
}

function Loaded<T>({ state, retry, children }: { state: RequestState<T>; retry: () => void; children: (data: T) => ReactNode }) {
  if (state.status === 'loading') return <Skeleton className="h-64 w-full" />
  if (state.status === 'error') return <ApiError onRetry={retry} />
  return children(state.data)
}

function Comments({ channels, all }: { channels: CommentChannel[]; all: boolean }) {
  if (channels.length === 0) {
    return (
      <Empty>
        {all ? 'No channel has a YouTube account, so no comments. ' : 'This channel has no YouTube account, so no comments. '}
        <SettingsLink>Open Settings</SettingsLink>
      </Empty>
    )
  }
  const on = channels.filter((channel) => channel.enabled)
  const off = channels.filter((channel) => !channel.enabled)
  const waiting = on.filter((channel) => !channel.synced_at && !channel.error)
  const errors = new Map<string, CommentChannel[]>()
  for (const channel of on) {
    if (channel.error) errors.set(channel.error, [...(errors.get(channel.error) ?? []), channel])
  }
  const rows = on
    .flatMap((channel) => channel.comments.map((comment) => ({ comment, channel })))
    .sort((a, b) => b.comment.published_at.localeCompare(a.comment.published_at))

  return (
    <>
      {off.length > 0 && (
        <Note>
          Comments are switched off for {names(off)}. <SettingsLink>Open Settings</SettingsLink>
        </Note>
      )}
      {[...errors].map(([error, failed]) => (
        <Note key={error} alert>
          The last fetch failed for {names(failed)}: {error} <SettingsLink href={CONNECTIONS}>Open Settings</SettingsLink>
        </Note>
      ))}
      {waiting.length > 0 && <Note>Not fetched yet for {names(waiting)}. Comments arrive with the next refresh.</Note>}
      {rows.length > 0 ? (
        <ul aria-label="Comments to answer" className="frame overflow-hidden">
          {rows.map(({ comment, channel }) => (
            <CommentRow key={`${channel.id}-${comment.id}`} comment={comment} channel={all ? channel : undefined} />
          ))}
        </ul>
      ) : (
        on.some((channel) => channel.synced_at) && <Empty>No comment waiting for an answer.</Empty>
      )}
    </>
  )
}

function Emails({ data, channels, all }: { data: Inbox; channels: InboxChannel[]; all: boolean }) {
  if (data.state === 'not_set_up') {
    return (
      <Empty>
        The mailbox is not set up, so no emails. <SettingsLink href={CONNECTIONS}>Set it up in Settings</SettingsLink>
      </Empty>
    )
  }
  const read = channels.filter((channel) => channel.state === 'ok')
  const off = channels.filter((channel) => channel.state === 'off')
  const without = channels.filter((channel) => channel.state === 'no_address')
  const byId = new Map(read.map((channel) => [channel.id, channel]))
  const rows = data.emails.filter((email) => byId.has(email.channel_id))
  const shown = (id: number) => rows.filter((email) => email.channel_id === id).length
  const cut = read.filter((channel) => (channel.unread ?? 0) > shown(channel.id))

  return (
    <>
      {data.state === 'error' && (
        <Note alert>
          {data.error} <SettingsLink href={CONNECTIONS}>Check the mailbox in Settings</SettingsLink>
        </Note>
      )}
      {without.length > 0 && (
        <Note>
          No email address for {names(without)}. <SettingsLink>Add one in Settings</SettingsLink>
        </Note>
      )}
      {off.length > 0 && (
        <Note>
          Unread emails are switched off for {names(off)}. <SettingsLink>Open Settings</SettingsLink>
        </Note>
      )}
      {cut.map((channel) => (
        <Note key={channel.id}>
          Showing the {shown(channel.id)} newest of {channel.unread} unread emails for {channel.name}.
        </Note>
      ))}
      {rows.length > 0 ? (
        <ul aria-label="Unread emails" className="frame overflow-hidden">
          {rows.map((email, index) => (
            <li
              key={index}
              className="grid gap-x-4 gap-y-1 border-b px-4 py-3 last:border-b-0 sm:grid-cols-[minmax(0,1fr)_auto] lg:grid-cols-[14rem_minmax(0,1fr)_auto]"
            >
              <p className="min-w-0 font-semibold break-words">{email.sender || 'Unknown sender'}</p>
              <p className="min-w-0 break-words sm:max-lg:col-span-2 sm:max-lg:row-start-2">
                {email.subject || <span className="text-muted-foreground">No subject</span>}
              </p>
              <p className="flex min-w-0 items-center gap-3 text-sm text-muted-foreground tabular-nums max-sm:flex-wrap sm:justify-end sm:max-lg:col-start-2 sm:max-lg:row-start-1">
                {all && <RowChannelName channel={byId.get(email.channel_id)!} />}
                {email.date && <time dateTime={email.date}>{dates.format(new Date(email.date))}</time>}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        data.state === 'ok' && read.length > 0 && <Empty>No unread email.</Empty>
      )}
    </>
  )
}

function Note({ children, alert }: { children: ReactNode; alert?: boolean }) {
  return (
    <p role={alert ? 'alert' : undefined} className={alert ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}>
      {children}
    </p>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="frame p-5 text-muted-foreground">{children}</p>
}

function SettingsLink({ href = '#/settings', children }: { href?: string; children: ReactNode }) {
  return (
    <a href={appHref(href)} className="underline underline-offset-4 hover:text-foreground">
      {children}
    </a>
  )
}
