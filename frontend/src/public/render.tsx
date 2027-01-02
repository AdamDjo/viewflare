import type { ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { Contact } from './contact'
import { Home } from './home'
import { Privacy } from './privacy'
import { Terms } from './terms'

const PAGES: { name: string; title: string; description: string; page: () => ReactElement }[] = [
  {
    name: 'home',
    title: 'ViewFlare · One dashboard for all your YouTube channels',
    description: 'How each video is doing, what to fix and who is waiting for an answer, across your channels.',
    page: Home,
  },
  {
    name: 'privacy',
    title: 'Privacy policy · ViewFlare',
    description: 'What ViewFlare reads, what it stores, for how long, and how to erase it.',
    page: Privacy,
  },
  { name: 'terms', title: 'Terms of use · ViewFlare', description: 'The terms of this ViewFlare service.', page: Terms },
  { name: 'contact', title: 'Contact · ViewFlare', description: 'Where to write to who runs this ViewFlare.', page: Contact },
]

export const render = () =>
  PAGES.map(({ name, title, description, page: Page }) => ({
    name,
    head: `<title>${title}</title>\n    <meta name="description" content="${description}" />`,
    body: renderToStaticMarkup(<Page />),
  }))
