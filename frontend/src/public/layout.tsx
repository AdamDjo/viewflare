import type { ReactNode } from 'react'

import { BrandMark } from '@/components/brand-mark'
import { buttonVariants } from '@/components/ui/button'

// Put in by the server from the operator's settings (backend/viewflare/api/public_pages.py).
export const OPERATOR = '{{operator_name}}'
export const COUNTRY = '{{operator_country}}'
export const EMAIL = '{{contact_email}}'
export const BACKUP_DAYS = '{{backup_days}}'

/** The date of the text of the privacy policy and of the terms: change it with them. */
export const UPDATED = '31 December 2026'

export const SOURCE_URL = 'https://github.com/AdamDjo/viewflare'
export const YOUTUBE_TERMS_URL = 'https://www.youtube.com/t/terms'
export const GOOGLE_PRIVACY_URL = 'https://www.google.com/policies/privacy'
export const GOOGLE_PERMISSIONS_URL = 'https://security.google.com/settings/security/permissions'

const PAGES = [
  ['/privacy', 'Privacy'],
  ['/terms', 'Terms'],
  ['/contact', 'Contact'],
] as const

export function Link({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} className="underline decoration-1 hover:decoration-2">
      {children}
    </a>
  )
}

export function Layout({ current, children }: { current: string; children: ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col">
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-primary px-3 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      {/* The app's rail, laid flat. */}
      <header data-sidebar="sidebar" className="border-b-2 border-foreground bg-sidebar text-sidebar-foreground">
        <div className="mx-auto flex min-h-16 w-full max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6 lg:px-10">
          <a href="/" className="flex items-center gap-3">
            <BrandMark className="size-9 text-sidebar-primary" />
            <span data-wordmark className="font-heading text-2xl leading-none font-extrabold uppercase">
              ViewFlare
            </span>
          </a>
          <a href="/app" className={buttonVariants({ size: 'lg', className: 'px-4' })}>
            Sign in
          </a>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-7xl flex-1 px-4 outline-none sm:px-6 lg:px-10">
        {children}
      </main>
      <footer className="border-t-2 border-foreground">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-4 px-4 py-8 text-sm sm:px-6 lg:px-10">
          <nav aria-label="Legal and contact">
            <ul className="flex flex-wrap gap-x-6 gap-y-2 font-medium">
              {PAGES.map(([href, label]) => (
                <li key={href}>
                  <a
                    href={href}
                    aria-current={current === href ? 'page' : undefined}
                    className="underline decoration-1 hover:decoration-2 aria-[current=page]:decoration-2"
                  >
                    {label}
                  </a>
                </li>
              ))}
              <li>
                <Link href={SOURCE_URL}>Source code (AGPL-3.0)</Link>
              </li>
              <li>
                <Link href={YOUTUBE_TERMS_URL}>YouTube Terms of Service</Link>
              </li>
              <li>
                <Link href={GOOGLE_PRIVACY_URL}>Google Privacy Policy</Link>
              </li>
            </ul>
          </nav>
          <p className="max-w-[70ch] text-muted-foreground">
            This ViewFlare is run by {OPERATOR}. ViewFlare uses YouTube API Services. It is an independent
            project, not made or endorsed by YouTube or Google.
          </p>
        </div>
      </footer>
    </div>
  )
}
