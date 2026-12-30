import { useContext, useState } from 'react'
import { LogOut } from 'lucide-react'

import { ChannelAvatar } from '@/components/channel-avatar'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { SidebarMenuButton, SidebarMenuItem } from '@/components/ui/sidebar'
import { api, toApiError } from '@/lib/api'
import { SignedInUser } from '@/lib/session'

/** The signed-in person at the foot of the sidebar, with the way out. Nothing in local mode. */
export function AccountMenu() {
  const user = useContext(SignedInUser)
  const [failure, setFailure] = useState<string | null>(null)
  if (!user) return null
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
