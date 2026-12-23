import { cn } from '@/lib/utils'

/** Tabs with arrow key support. The panel of tab `x` has the id `panel-x`. */
export function TabBar<T extends string>({
  label,
  tabs,
  current,
  onChange,
}: {
  label: string
  tabs: { id: T; label: string }[]
  current: T
  onChange: (tab: T) => void
}) {
  function move(event: React.KeyboardEvent, index: number) {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    event.preventDefault()
    const next = tabs[(index + step + tabs.length) % tabs.length]
    onChange(next.id)
    document.getElementById(`tab-${next.id}`)?.focus()
  }

  return (
    <div role="tablist" aria-label={label} className="frame flex w-fit max-w-full gap-1 overflow-x-auto overflow-y-hidden p-1">
      {tabs.map((item, index) => {
        const selected = item.id === current
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            id={`tab-${item.id}`}
            aria-selected={selected}
            aria-controls={`panel-${item.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => move(event, index)}
            className={cn(
              'min-h-9 shrink-0 rounded-md px-4 text-sm font-semibold whitespace-nowrap focus-visible:outline-offset-[-2px]',
              selected ? 'bg-foreground text-background' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {item.label}
          </button>
        )
      })}
    </div>
  )
}
