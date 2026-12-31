import { Sparkline } from '@/components/sparkline'
import { buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Layout, Link, SOURCE_URL } from './layout'

// Invented channels and figures, for the drawing only.
const EXAMPLE: { name: string; views: string; note: string; days: number[] }[] = [
  { name: 'Cedar Workshop', views: '12,480', note: 'Above usual', days: [3, 4, 4, 6, 5, 9, 12] },
  { name: 'Night Kitchen', views: '4,310', note: '2 comments to answer', days: [5, 5, 4, 5, 6, 5, 6] },
  { name: 'Pocket Orbit', views: '960', note: 'No new video for 2 weeks', days: [6, 5, 4, 3, 3, 2, 2] },
]

const SEES: [title: string, text: string][] = [
  ['Every video', 'Views, likes and comments of your channels, with their history, hour by hour in the first week.'],
  [
    'Studio figures',
    'Once you connect a channel: thumbnail click-through rate, watch time, subscribers gained, traffic sources, search terms and retention.',
  ],
  ['What to fix', 'Each video against what its own channel usually does, in one plain sentence. No sentence without enough data.'],
  ['Who is waiting', 'The comments you have not answered yet, newest first, across channels.'],
  ['What comes next', 'A calendar of releases, published and scheduled.'],
  ['Growth and money', 'Where viewers stop between a thumbnail and a subscription, and what views may earn.'],
]

const ASKS: [title: string, text: string][] = [
  ['To sign in', 'Your name and email address, to know who you are.'],
  [
    'To connect a channel, if you choose to',
    'Read-only access to your YouTube channel and its analytics, to show you the figures that only you can see.',
  ],
  [
    'For real revenue, if you turn it on',
    'Read-only access to your estimated revenue, to show it next to your views.',
  ],
]

export function Home() {
  return (
    <Layout current="/">
      <section className="grid gap-10 py-10 sm:py-16 lg:grid-cols-[minmax(0,1fr)_minmax(0,28rem)] lg:items-center lg:gap-16">
        <div className="flex flex-col items-start gap-6">
          <h1 className="font-heading text-6xl leading-[0.9] font-extrabold text-balance uppercase sm:text-8xl xl:text-9xl">
            All your channels on one bill
          </h1>
          <p className="max-w-[52ch] text-lg text-pretty">
            ViewFlare is a dashboard for creators who run several YouTube channels. See how each video is doing,
            what to fix and who is waiting for an answer, without opening one studio per channel.
          </p>
          <div className="flex flex-wrap gap-3">
            <a href="/app" className={buttonVariants({ size: 'lg', className: 'h-11 px-5 text-base' })}>
              Sign in
            </a>
            <a
              href={SOURCE_URL}
              className={buttonVariants({ variant: 'outline', size: 'lg', className: 'h-11 border-2 border-foreground px-5 text-base dark:border-foreground' })}
            >
              Source code
            </a>
          </div>
          <p className="max-w-[52ch] text-muted-foreground">
            By invitation for now: you need a link from the person who runs it to create an account.
          </p>
        </div>

        <figure className="flex flex-col gap-5 pr-1.5">
          <ul className="flex flex-col gap-6">
            {EXAMPLE.map((channel) => (
              <li key={channel.name}>
                <Card offset="lg" className="grid grid-cols-[minmax(0,1fr)_4.5rem] items-center gap-x-3 p-4 sm:grid-cols-[minmax(0,1fr)_7rem] sm:gap-x-4 tabular-nums">
                  <div className="min-w-0">
                    <p className="font-heading text-2xl leading-tight font-extrabold uppercase">{channel.name}</p>
                    <p className="text-2xl font-semibold">
                      {channel.views} <span className="text-sm font-normal text-muted-foreground">views in 7 days</span>
                    </p>
                    <p className="text-sm text-muted-foreground">{channel.note}</p>
                  </div>
                  <Sparkline points={channel.days.map((views, day) => [String(day), views])} />
                </Card>
              </li>
            ))}
          </ul>
          <figcaption className="text-sm text-muted-foreground">
            A drawing of the overview, with invented channels and figures.
          </figcaption>
        </figure>
      </section>

      <section aria-labelledby="sees" className="border-t-2 border-foreground py-12 sm:py-16">
        <h2 id="sees" className="font-heading mb-8 text-4xl leading-none font-extrabold uppercase sm:text-5xl">
          What you see
        </h2>
        <dl className="grid gap-x-16 md:grid-cols-2">
          {SEES.map(([title, text]) => (
            <div key={title} className="flex flex-col gap-1 border-t py-5">
              <dt className="font-heading text-2xl leading-none font-extrabold uppercase">{title}</dt>
              <dd className="max-w-[52ch] text-pretty text-muted-foreground">{text}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="asks" className="border-t-2 border-foreground py-12 sm:py-16">
        <h2 id="asks" className="font-heading mb-3 text-4xl leading-none font-extrabold uppercase sm:text-5xl">
          What it asks Google for
        </h2>
        <p className="mb-8 max-w-[60ch] text-pretty">
          ViewFlare never posts, replies or edits anything on your channel. You can disconnect a channel, and export
          your data or delete your account at any time. The <Link href="/privacy">privacy policy</Link> says what
          is stored and for how long.
        </p>
        <dl className="frame divide-y px-4 sm:px-6">
          {ASKS.map(([title, text]) => (
            <div key={title} className="grid gap-1 py-4 md:grid-cols-[18rem_1fr] md:gap-8">
              <dt className="font-semibold">{title}</dt>
              <dd className="max-w-[60ch] text-pretty text-muted-foreground">{text}</dd>
            </div>
          ))}
        </dl>
      </section>
    </Layout>
  )
}
