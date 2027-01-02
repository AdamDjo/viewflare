import { useContext, useState } from 'react'
import { LogOut, ScrollText, ShieldCheck, UserRound } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { SidebarMenuButton, SidebarMenuItem, useSidebar } from '@/components/ui/sidebar'
import { api, toApiError } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { ACCOUNT, useRoute } from '@/lib/routes'
import { PublicPages, SignedInUser } from '@/lib/session'

/**
 * The signed-in person at the foot of the sidebar, with their account and the way out. In local
 * mode nobody signs in: only the way to the account page.
 */
export function AccountMenu() {
  const user = useContext(SignedInUser)
  const publicPages = useContext(PublicPages)
  const [failure, setFailure] = useState<string | null>(null)
  const route = useRoute()
  const { setOpenMobile } = useSidebar()
  const account = (
    <a
      href={appHref(ACCOUNT.path)}
      aria-current={route.id === 'account' ? 'page' : undefined}
      onClick={() => setOpenMobile(false)}
    >
      <UserRound aria-hidden="true" />
      <span>{ACCOUNT.label}</span>
    </a>
  )
  if (!user) {
    return (
      <SidebarMenuItem>
        <SidebarMenuButton asChild tooltip={ACCOUNT.label} isActive={route.id === 'account'}>
          {account}
        </SidebarMenuButton>
      </SidebarMenuItem>
    )
  }
  const name = user.name ?? user.email

  async function signOut() {
    setFailure(null)
    try {
      await api.signOut()
      // A fresh load: nothing of this account stays on the page.
      window.location.assign('/')
    } catch (caught) {
      setFailure(toApiError(caught).message)
    }
  }

  return (
    <SidebarMenuItem>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <SidebarMenuButton tooltip={name} className="group-data-[collapsible=icon]:p-1!">
            <ChannelAvatar name={name} url={null} className="border-[1.5px] border-foreground" />
            <span>{name}</span>
          </SidebarMenuButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="start" className="w-60">
          <DropdownMenuLabel className="truncate">{user.email}</DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>{account}</DropdownMenuItem>
          {publicPages && (
            <>
              <DropdownMenuItem asChild>
                <a href="/privacy">
                  <ShieldCheck aria-hidden="true" />
                  Privacy
                </a>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <a href="/terms">
                  <ScrollText aria-hidden="true" />
                  Terms
                </a>
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuItem onSelect={() => void signOut()}>
            <LogOut aria-hidden="true" />
            Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {failure && (
        <p role="alert" className="px-2 pt-1 text-xs group-data-[collapsible=icon]:sr-only">
          {failure}
        </p>
      )}
    </SidebarMenuItem>
  )
}
