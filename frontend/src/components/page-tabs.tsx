import type { ReactNode } from 'react'

import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { setTab, useTab } from '@/lib/filter'

export type PageTab = { id: string; label: string; count?: number; content: ReactNode }

/**
 * The sections of a page, one at a time, `initial` or the first by default. The open one is written in the
 * address, so Back and a reload return to it.
 */
export function PageTabs({ label, tabs, initial }: { label: string; tabs: PageTab[]; initial?: string }) {
  const asked = useTab()
  const current = tabs.find((tab) => tab.id === asked) ?? tabs.find((tab) => tab.id === initial) ?? tabs[0]
  return (
    <Tabs value={current.id} onValueChange={setTab}>
      <TabsList aria-label={label}>
        {tabs.map((tab) => (
          <TabsTrigger key={tab.id} value={tab.id}>
            {tab.label}
            {!!tab.count && <Badge className={tab.id === current.id ? 'bg-primary text-primary-foreground' : 'bg-background'}>{tab.count}</Badge>}
          </TabsTrigger>
        ))}
      </TabsList>
      <TabsContent value={current.id}>{current.content}</TabsContent>
    </Tabs>
  )
}
