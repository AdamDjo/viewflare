import { TriangleAlert } from 'lucide-react'

import { cn } from '@/lib/utils'

/** A confirmation as a toast that fades, and an error that stays in place. */
export function ActionNotices({ notice, failure }: { notice: string; failure: string | null }) {
  return (
    <>
      <p
        role="status"
        className={cn(
          notice
            ? 'fixed inset-x-4 bottom-4 z-50 mx-auto w-fit max-w-md rounded-md border border-border bg-popover px-4 py-2.5 text-sm text-popover-foreground shadow-md'
            : 'sr-only',
        )}
      >
        {notice}
      </p>
      {failure && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {failure}
        </p>
      )}
    </>
  )
}
