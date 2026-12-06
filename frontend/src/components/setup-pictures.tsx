import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

/** A made-up Google Cloud screen with the fields to fill circled and numbered. No real data. */
function MockWindow({ title, caption, children }: { title: string; caption: string; children: ReactNode }) {
  return (
    <figure className="flex flex-col gap-1.5" aria-label={caption}>
      <div aria-hidden="true" className="overflow-hidden rounded-md border border-border bg-background text-xs">
        <div className="flex items-center gap-1.5 border-b border-border bg-muted px-3 py-1.5">
          <span className="size-2 rounded-full bg-border" />
          <span className="size-2 rounded-full bg-border" />
          <span className="size-2 rounded-full bg-border" />
          <span className="ml-2 font-medium text-muted-foreground">{title}</span>
        </div>
        <div className="flex flex-col gap-2.5 p-3">{children}</div>
      </div>
      <figcaption className="text-xs text-muted-foreground">{caption}</figcaption>
    </figure>
  )
}

function Mark({ n }: { n: number }) {
  return (
    <span className="grid size-4 shrink-0 place-items-center rounded-full bg-primary text-[10px] font-bold text-primary-foreground">
      {n}
    </span>
  )
}

function MockField({
  label,
  value,
  mark,
  chip,
}: {
  label: string
  value: string
  mark?: number
  chip?: boolean
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-muted-foreground">{label}</span>
      <span className="flex items-center gap-2">
        <span
          className={cn(
            'flex-1 truncate rounded border px-2 py-1',
            mark ? 'border-primary ring-2 ring-primary/40' : 'border-border',
            chip && 'font-medium',
          )}
        >
          {value}
        </span>
        {mark && <Mark n={mark} />}
      </span>
    </div>
  )
}

function MockButton({ children, mark }: { children: ReactNode; mark?: number }) {
  return (
    <span className="flex items-center gap-2">
      <span
        className={cn(
          'rounded bg-muted px-2.5 py-1 font-medium',
          mark && 'ring-2 ring-primary/40 outline outline-1 outline-primary',
        )}
      >
        {children}
      </span>
      {mark && <Mark n={mark} />}
    </span>
  )
}

export function ConsentPicture() {
  return (
    <MockWindow
      title="Google Auth Platform > Audience"
      caption="1. Publishing status says Testing. 2. Click Publish app, then confirm."
    >
      <MockField label="Publishing status" value="Testing" mark={1} />
      <MockButton mark={2}>Publish app</MockButton>
    </MockWindow>
  )
}

export function ClientPicture({ redirectUri }: { redirectUri: string }) {
  return (
    <MockWindow
      title="Google Auth Platform > Clients > Create client"
      caption="Fill the two circled fields. Everything else can stay as it is."
    >
      <MockField label="Application type" value="Web application" mark={1} />
      <MockField label="Name" value="ViewFlare" />
      <MockField label="Authorized redirect URIs: Add URI" value={redirectUri} mark={2} />
      <MockButton>Create</MockButton>
    </MockWindow>
  )
}

export function KeyPicture() {
  return (
    <MockWindow
      title="APIs & Services: Credentials"
      caption="1. Click Create credentials. 2. Choose API key. 3. Copy the key that appears."
    >
      <MockButton mark={1}>+ Create credentials</MockButton>
      <MockField label="Menu" value="API key" mark={2} />
      <MockField label="Your API key" value="AIza…" mark={3} />
    </MockWindow>
  )
}
