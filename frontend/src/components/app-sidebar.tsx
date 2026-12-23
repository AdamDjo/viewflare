import { ApiVersion } from '@/components/api-status'
import { BrandMark } from '@/components/brand-mark'
import { ChannelAvatar } from '@/components/channel-avatar'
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
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from '@/components/ui/sidebar'
import type { FilterChannel } from '@/lib/api'
import { appHref } from '@/lib/filter'
import { ROUTES, type Route } from '@/lib/routes'

export function AppSidebar({
  current,
  channels,
  channel,
}: {
  current: Route
  channels: FilterChannel[]
  /** The channel whose page is open. */
  channel?: number
}) {
  const { isMobile, setOpenMobile } = useSidebar()
  const closeOnMobile = () => isMobile && setOpenMobile(false)
  const [overview, ...others] = ROUTES

  const item = (route: Route) => (
    <SidebarMenuItem key={route.id}>
      <SidebarMenuButton asChild isActive={route.id === current.id} tooltip={route.label} className="data-active:font-semibold">
        <a href={appHref(route.path)} aria-current={route.id === current.id ? 'page' : undefined} onClick={closeOnMobile}>
          <route.icon />
          <span>{route.label}</span>
        </a>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )

  return (
    <Sidebar collapsible="icon">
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
            <SidebarGroup className="pb-0">
              <SidebarGroupLabel>Channels</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu aria-label="Channels">
                  {channels.map((one) => (
                    <SidebarMenuItem key={one.id}>
                      <SidebarMenuButton
                        asChild
                        isActive={one.id === channel}
                        tooltip={one.name}
                        className="group-data-[collapsible=icon]:p-1.5! data-active:font-semibold"
                      >
                        <a
                          href={appHref(`#/channels/${one.id}`)}
                          aria-current={one.id === channel ? 'page' : undefined}
                          onClick={closeOnMobile}
                        >
                          <ChannelAvatar name={one.name} url={one.avatar_url} />
                          <span>{one.name}</span>
                        </a>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          )}
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>{others.map(item)}</SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </nav>
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <ThemeMenu />
          </SidebarMenuItem>
        </SidebarMenu>
        <ApiVersion />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
