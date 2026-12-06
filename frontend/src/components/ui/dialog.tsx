import * as React from 'react'
import { Dialog as DialogPrimitive, Slot } from 'radix-ui'
import { XIcon } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

const Dialog = DialogPrimitive.Root
const DialogTrigger = DialogPrimitive.Trigger

/**
 * A centered modal; on a phone it fills the width and scrolls when the form is tall.
 * It owns the padding and the gap between its parts: put a `DialogHeader`, then a
 * `DialogBody` (or the form itself) ending with a `DialogFooter`, and never add padding.
 */
function DialogContent({ className, children, ...props }: React.ComponentProps<typeof DialogPrimitive.Content>) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/50 data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0" />
      <DialogPrimitive.Content
        className={cn(
          'fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 flex-col gap-6 overflow-y-auto rounded-lg border border-border bg-popover p-6 text-popover-foreground shadow-lg sm:gap-8 sm:p-8',
          className,
        )}
        {...props}
      >
        {children}
        <DialogPrimitive.Close asChild>
          <Button variant="ghost" size="icon" className="absolute top-3 right-3 size-8">
            <XIcon aria-hidden="true" />
            <span className="sr-only">Close</span>
          </Button>
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  )
}

const DialogTitle = DialogPrimitive.Title
const DialogDescription = DialogPrimitive.Description

/** Title and at most one short help line, with room on the right for the close button. */
function DialogHeader({ title, help }: { title: string; help?: string }) {
  return (
    <div className="flex flex-col gap-2 pr-6">
      <DialogTitle className="text-lg font-semibold">{title}</DialogTitle>
      {help ? (
        <DialogDescription className="max-w-[60ch] text-pretty text-muted-foreground">{help}</DialogDescription>
      ) : (
        <DialogDescription className="sr-only">{title}</DialogDescription>
      )}
    </div>
  )
}

/** The fields of a modal, stacked. Use `asChild` to make the form itself the body. */
function DialogBody({ className, asChild, ...props }: React.ComponentProps<'div'> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : 'div'
  return <Comp className={cn('flex flex-col gap-5', className)} {...props} />
}

/** The row of buttons at the bottom of a modal, main action first. */
function DialogFooter({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      className={cn('flex flex-col gap-3 border-t border-border pt-5 sm:flex-row sm:items-center', className)}
      {...props}
    />
  )
}

export { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger }
