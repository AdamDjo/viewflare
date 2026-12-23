import { BrandMark } from '@/components/brand-mark'
import { ThemeMenu } from '@/components/theme-menu'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from '@/components/ui/sidebar'
import { appHref } from '@/lib/filter'
import { ROUTES, type Route } from '@/lib/routes'

export function AppSidebar({ current }: { current: Route }) {
  const { isMobile, setOpenMobile } = useSidebar()
  const closeOnMobile = () => isMobile && setOpenMobile(false)

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild className="hover:bg-transparent active:bg-transparent">
              <a href={appHref('#/')} onClick={closeOnMobile}>
                <BrandMark className="size-8 shrink-0 text-sidebar-primary" />
                <span data-wordmark className="font-heading text-2xl font-extrabold uppercase">ViewFlare</span>
              </a>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupContent>
            <SidebarMenu aria-label="Main">
              {ROUTES.map((route) => (
                <SidebarMenuItem key={route.id}>
                  <SidebarMenuButton
                    asChild
                    isActive={route.id === current.id}
                    tooltip={route.label}
                    className="data-active:font-semibold"
                  >
                    <a
                      href={appHref(route.path)}
                      aria-current={route.id === current.id ? 'page' : undefined}
                      onClick={closeOnMobile}
                    >
                      <route.icon />
                      <span>{route.label}</span>
                      {route.isNew && (
                        <span className="ml-auto rounded-full bg-sidebar-primary px-1.5 text-[0.625rem] font-bold text-sidebar-primary-foreground group-data-[collapsible=icon]:hidden">
                          NEW
                        </span>
                      )}
                    </a>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <ThemeMenu />
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
