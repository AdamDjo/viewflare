import { useEffect, useRef } from 'react'

import { ApiStatus } from '@/components/api-status'
import { AppSidebar } from '@/components/app-sidebar'
import { SetupAssistant } from '@/components/setup-assistant'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useRoute } from '@/lib/routes'
import { CommentsPage } from '@/pages/comments'
import { ComingSoonPage } from '@/pages/coming-soon'
import { InsightsPage } from '@/pages/insights'
import { OverviewPage } from '@/pages/overview'
import { SettingsPage } from '@/pages/settings'
import { VideosPage } from '@/pages/videos'

export default function App() {
  const route = useRoute()
  const title = useRef<HTMLHeadingElement>(null)
  const firstRender = useRef(true)

  useEffect(() => {
    document.title = route.id === 'overview' ? 'ViewFlare' : `${route.label} · ViewFlare`
    // Move focus to the new page's title so screen readers announce it; not on first load.
    if (firstRender.current) firstRender.current = false
    else title.current?.focus()
  }, [route])

  return (
    <TooltipProvider>
      <a
        href="#main"
        onClick={(event) => {
          event.preventDefault()
          document.getElementById('main')?.focus()
        }}
        className="sr-only z-50 rounded-md bg-primary px-3 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <SetupAssistant />
      <SidebarProvider>
        <AppSidebar current={route} />
        <SidebarInset>
          <header className="sticky top-0 z-10 flex h-16 shrink-0 items-center gap-3 border-b bg-background px-4 sm:px-6">
            <SidebarTrigger className="-ml-1" />
            <h1 ref={title} tabIndex={-1} className="font-heading outline-none text-3xl leading-none font-extrabold uppercase">
              {route.label}
            </h1>
            <div className="ml-auto">
              <ApiStatus />
            </div>
          </header>
          <main id="main" tabIndex={-1} className="flex flex-1 flex-col p-4 outline-none sm:p-6 lg:p-10">
            {route.id === 'overview' ? (
              <OverviewPage />
            ) : route.id === 'videos' ? (
              <VideosPage />
            ) : route.id === 'comments' ? (
              <CommentsPage />
            ) : route.id === 'settings' ? (
              <SettingsPage />
            ) : route.id === 'insights' ? (
              <InsightsPage />
            ) : (
              <ComingSoonPage route={route} />
            )}
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
