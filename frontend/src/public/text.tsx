import type { ReactNode } from 'react'

import { Layout, UPDATED } from './layout'

/** A page of text: a title, its date, and sections at a reading width. */
export function TextPage({
  current,
  title,
  dated = false,
  children,
}: {
  current: string
  title: string
  dated?: boolean
  children: ReactNode
}) {
  return (
    <Layout current={current}>
      <article className="max-w-[68ch] py-10 text-pretty sm:py-16">
        <h1 className="font-heading text-5xl leading-none font-extrabold uppercase sm:text-6xl">{title}</h1>
        {dated && <p className="mt-3 text-muted-foreground">Last updated: {UPDATED}.</p>}
        <div className="mt-8 flex flex-col gap-10">{children}</div>
      </article>
    </Layout>
  )
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3 border-t pt-5 [&_h3]:mt-2 [&_h3]:font-semibold [&_ul]:flex [&_ul]:list-disc [&_ul]:flex-col [&_ul]:gap-2 [&_ul]:pl-5">
      <h2 className="font-heading text-2xl leading-none font-extrabold uppercase sm:text-3xl">{title}</h2>
      {children}
    </section>
  )
}
