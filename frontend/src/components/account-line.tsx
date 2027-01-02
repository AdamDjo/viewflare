import { useState } from 'react'
import { LoaderCircle } from 'lucide-react'

import { InstagramDialog, InstagramStatus } from '@/components/instagram'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { api, toApiError, type Account, type Channel } from '@/lib/api'
import { PLATFORM_LABELS } from '@/lib/format'
import { useNetworkOn } from '@/lib/networks'
import { openSetupAssistant } from '@/lib/setup-events'
import { cn } from '@/lib/utils'
import { erasureWarning } from '@/lib/studio'

/** Why a channel without Google has no Studio figures. */
const STUDIO_MISSING =
  'Studio stats are missing for this channel: click-through rate, watch time and subscribers gained per video.'

const RECONNECT_LINK =
  'relative z-10 min-h-6 rounded-sm font-semibold text-destructive underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring'

/** One account of a channel: its network, name and state, with a Connect button when it is not connected. */
export function AccountLine({ account, channel }: { account: Account; channel: Channel }) {
  const [connectingInstagram, setConnectingInstagram] = useState(false)
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const label = account.handle ?? account.platform_id ?? account.url ?? ''
  const platform = PLATFORM_LABELS[account.platform]
  const isArchived = account.archived_at !== null
  // Only Settings lists an account of a network that is off, with nothing to do on it.
  const off = !useNetworkOn()(account.platform)
  if (off) {
    return (
      <li className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-muted-foreground">
        <span className="font-medium">{platform}</span>
        <span className="break-all">{label}</span>
        <span>
          <span className="max-sm:hidden">· </span>Off
        </span>
      </li>
    )
  }
  const youtube = account.platform === 'youtube' && account.platform_id !== null && !isArchived
  const instagram = account.platform === 'instagram' && !isArchived

  async function connectGoogle() {
    setOpening(true)
    setError(null)
    try {
      // Google needs its keys first: the assistant takes the user through them.
      // A guest cannot set keys up: the request below says what is missing.
      const { server, google } = await api.connections()
      if (server && google.state === 'not_set_up') {
        setOpening(false)
        openSetupAssistant()
        return
      }
      const { url } = await api.connectGoogle(channel.id)
      window.location.assign(url)
    } catch (caught) {
      setError(toApiError(caught).message)
      setOpening(false)
    }
  }

  const connectButton = (name: string, onClick: () => void) => (
    <Button
      size="sm"
      variant="outline"
      // Above the link that covers a whole Overview card.
      className="relative z-10"
      disabled={opening}
      onClick={onClick}
    >
      {opening && <LoaderCircle className="animate-spin" aria-hidden="true" />}
      Connect {name}
    </Button>
  )

  return (
    <li className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
      <span className="font-medium">{platform}</span>
      <span className={cn((isArchived || account.platform_id === null) && 'text-muted-foreground', 'break-all')}>{label}</span>
      {youtube && account.google?.connected === false && (
        <Tooltip>
          <TooltipTrigger asChild>{connectButton('Google', () => void connectGoogle())}</TooltipTrigger>
          <TooltipContent>{STUDIO_MISSING}</TooltipContent>
        </Tooltip>
      )}
      {youtube &&
        account.google?.connected &&
        (account.google.needs_reconnect ? (
          <>
            <button type="button" onClick={() => void connectGoogle()} className={RECONNECT_LINK}>
              Reconnect Google
            </button>
            {account.google.erase_on && (
              <span className="text-destructive">{erasureWarning(account.google).trim()}</span>
            )}
          </>
        ) : (
          <span className="text-muted-foreground">
            {/* On a phone it takes its own line, where a leading dot reads as a stray mark. */}
            <span className="max-sm:hidden">· </span>Google connected
            {account.google.sync_pending
              ? account.google.sync_error
                ? ' · Import delayed. Retrying automatically.'
                : ' · Importing videos and stats…'
              : account.google.error
                ? ' · Studio stats unavailable. Try refreshing videos later.'
                : account.google.reporting_pending && ' · More reports will load automatically.'}
            {account.google.reporting_error && <span className="block text-destructive">{account.google.reporting_error}</span>}
          </span>
        ))}
      {isArchived && <span className="text-muted-foreground"><span className="max-sm:hidden">· </span>Archived</span>}
      {instagram &&
        (!account.instagram ? (
          connectButton('Instagram', () => setConnectingInstagram(true))
        ) : account.instagram.needs_reconnect ? (
          <button type="button" onClick={() => setConnectingInstagram(true)} className={RECONNECT_LINK}>
            Reconnect Instagram
          </button>
        ) : (
          <InstagramStatus account={account} />
        ))}
      {account.platform === 'tiktok' && !isArchived && <span className="text-muted-foreground"><span className="max-sm:hidden">· </span>Coming soon</span>}
      {error && <span className="text-destructive">{error}</span>}
      {connectingInstagram && <InstagramDialog channel={channel} onClose={() => setConnectingInstagram(false)} />}
    </li>
  )
}
