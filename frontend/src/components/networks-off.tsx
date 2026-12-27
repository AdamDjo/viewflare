import type { Account } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { PLATFORM_LABELS } from '@/lib/format'

/** A channel whose only networks are off: say which, and where to turn them on. */
export function NetworksOff({ accounts }: { accounts: Account[] }) {
  const names = [...new Set(accounts.map((account) => PLATFORM_LABELS[account.platform]))]
  return (
    <p className="text-sm text-muted-foreground">
      {new Intl.ListFormat('en').format(names)} {names.length > 1 ? 'are' : 'is'} off.{' '}
      {/* Above the link that covers a whole Overview card. */}
      <a href={appHref('#/settings')} className="relative z-10 underline underline-offset-4 hover:text-foreground">
        Open Settings
      </a>
    </p>
  )
}
