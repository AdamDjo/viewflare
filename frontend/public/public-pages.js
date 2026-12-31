// For the public pages, which run nothing else. Before first paint.

// The app's own addresses start with #/ and the server never sees that part: a bookmark, a
// sign-in or an invitation link that lands on the home page goes on to the app.
const toApp = () => {
  if (location.pathname === '/' && location.hash.startsWith('#/')) {
    location.replace('/app' + location.hash)
  }
}
toApp()
addEventListener('hashchange', toApp)

// The appearance chosen in the app, or the system's. Keys match src/lib/theme.ts.
const root = document.documentElement
let theme = null
try {
  theme = localStorage.getItem('viewflare-theme')
  root.dataset.palette = localStorage.getItem('viewflare-palette') || 'marigold'
  root.dataset.titles = localStorage.getItem('viewflare-titles') || 'poster'
} catch {}
const dark = theme === 'dark' || (theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches)
root.classList.toggle('dark', dark)
