// The last step of `npm run build`: writes the public pages to HTML, from public.html as Vite
// built it, so they read without JavaScript.
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'

import { render } from './node_modules/.prerender/render.js'

const web = new URL('../backend/viewflare/web/', import.meta.url)
const pages = new URL('../backend/viewflare/web_pages/', import.meta.url)
const shell = readFileSync(new URL('public.html', web), 'utf8')

rmSync(pages, { recursive: true, force: true })
mkdirSync(pages)
for (const { name, head, body } of render()) {
  const page = shell.replace('<!--head-->', () => head).replace('<!--body-->', () => body)
  writeFileSync(new URL(`${name}.html`, pages), page)
}
// The empty shell is not a page.
rmSync(new URL('public.html', web))
