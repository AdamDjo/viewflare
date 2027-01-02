import { AccountMenu } from '@/components/account-menu'
import { ApiVersion } from '@/components/api-status'
import { BrandMark } from '@/components/brand-mark'
import { ChannelAvatar } from '@/components/channel-avatar'
import { ChannelSwitch } from '@/components/channel-switch'
import { ThemeMenu } from '@/components/theme-menu'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from '@/components/ui/sidebar'
import type { FilterChannel } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { ROUTES, type Route } from '@/lib/routes'
import { cn } from '@/lib/utils'

// The current entry in the family style: ink frame and a small offset. In light the rail is the
// accent, so the entry is paper; in dark it is the accent. The frame is always there, unseen,
// so nothing moves when the current entry changes.
const ENTRY =
  'border-2 border-transparent group-data-[collapsible=icon]:p-1.5! data-active:border-foreground data-active:bg-card data-active:font-semibold data-active:text-card-foreground data-active:shadow-[3px_3px_0_var(--foreground)] data-active:hover:bg-card data-active:hover:text-card-foreground dark:data-active:bg-pop dark:data-active:text-primary-foreground dark:data-active:shadow-[3px_3px_0_color-mix(in_oklch,var(--pop)_40%,transparent)] dark:data-active:hover:bg-pop dark:data-active:hover:text-primary-foreground'

export function AppSidebar({
  current,
  channels,
  channel,
  waiting,
  say,
}: {
  current: Route
  channels: FilterChannel[]
  /** The channel whose page is open. */
  channel?: number
  /** Comments to answer and unread emails; 0 shows nothing. */
  waiting: number
  say: (text: string) => void
}) {
  const { isMobile, setOpenMobile } = useSidebar()
  const closeOnMobile = () => isMobile && setOpenMobile(false)
  const [overview, ...others] = ROUTES

  const item = (route: Route) => {
    const count = route.id === 'inbox' ? waiting : 0
    return (
      <SidebarMenuItem key={route.id}>
        <SidebarMenuButton asChild isActive={route.id === current.id} tooltip={count ? `${route.label} (${count} waiting)` : route.label} className={ENTRY}>
          <a href={appHref(route.path)} aria-current={route.id === current.id ? 'page' : undefined} onClick={closeOnMobile}>
            <route.icon />
            <span>{route.label}</span>
            {count > 0 && <span className="sr-only">, {count} waiting</span>}
          </a>
        </SidebarMenuButton>
        {count > 0 && (
          <SidebarMenuBadge
            aria-hidden="true"
            className="right-2 text-muted-foreground peer-hover/menu-button:text-sidebar-accent-foreground peer-data-active/menu-button:text-card-foreground dark:peer-data-active/menu-button:text-primary-foreground"
          >
            {count}
          </SidebarMenuBadge>
        )}
      </SidebarMenuItem>
    )
  }

  return (
    <Sidebar collapsible="icon" className="border-foreground! border-r-2!">
      <SidebarHeader className="flex-row items-center group-data-[collapsible=icon]:flex-col">
        <SidebarMenu className="min-w-0 flex-1">
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild className="hover:bg-transparent active:bg-transparent">
              <a href={appHref('#/')} onClick={closeOnMobile}>
                <BrandMark className="size-8 shrink-0 text-sidebar-primary" />
                <span data-wordmark className="font-heading text-2xl font-extrabold uppercase group-data-[collapsible=icon]:hidden">ViewFlare</span>
              </a>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
        <SidebarTrigger className="hidden shrink-0 md:inline-flex" />
      </SidebarHeader>

      <SidebarContent>
        <nav aria-label="Main" className="contents">
          <SidebarGroup className="pb-0">
            <SidebarGroupContent>
              <SidebarMenu>{item(overview)}</SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
          {channels.length > 0 && (
            <SidebarGroup className="pt-4 pb-0">
              <SidebarGroupLabel>Channels</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu aria-label="Channels" className="gap-1.5">
                  {channels.map((one) => (
                    <SidebarMenuItem key={one.id}>
                      <SidebarMenuButton
                        asChild
                        isActive={one.id === channel}
                        tooltip={one.name}
                        className={`${ENTRY} h-9 pr-12 group-data-[collapsible=icon]:p-1!`}
                      >
                        <a
                          href={appHref(`#/channels/${one.id}`)}
                          aria-current={one.id === channel ? 'page' : undefined}
                          onClick={closeOnMobile}
                        >
                          <ChannelAvatar name={one.name} url={one.avatar_url} className={cn('border-[1.5px] border-foreground', one.off && 'opacity-40 grayscale')} />
                          {/* Faded rather than grey: the rail takes several colours. */}
                          <span className={cn(one.off && 'opacity-60')}>{one.name}</span>
                        </a>
                      </SidebarMenuButton>
                      {/* The current entry has its own background: ink on paper, or on the accent in the dark. */}
                      <ChannelSwitch
                        channel={one}
                        say={say}
                        className="dark:peer-data-active/menu-button:[--switch-ink:var(--primary-foreground)] dark:peer-data-active/menu-button:[--switch-paper:var(--primary)] group-data-[collapsible=icon]:dark:peer-data-active/menu-button:[--switch-ink:var(--foreground)] group-data-[collapsible=icon]:dark:peer-data-active/menu-button:[--switch-paper:var(--background)]"
                      />
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          )}
          <SidebarGroup className="pt-4">
            <SidebarGroupContent>
              <SidebarMenu className="gap-1.5">{others.map(item)}</SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </nav>
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <ThemeMenu />
          </SidebarMenuItem>
          <AccountMenu />
        </SidebarMenu>
        <ApiVersion />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
