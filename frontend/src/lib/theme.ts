import { useCallback, useEffect, useState } from 'react'

export type ThemeChoice = 'light' | 'dark' | 'system'
export type Palette = 'marigold' | 'ocean' | 'sage' | 'slate'
export type TitleStyle = 'poster' | 'plain'

// Keys and values also read by the pre-paint script in index.html: keep them in sync.
const THEMES: readonly ThemeChoice[] = ['light', 'dark', 'system']
const PALETTES: readonly Palette[] = ['marigold', 'ocean', 'sage', 'slate']
const TITLE_STYLES: readonly TitleStyle[] = ['poster', 'plain']

const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')

// Storage can be blocked (strict privacy settings): fall back to the default.
function read<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const stored = localStorage.getItem(key) as T | null
    return stored && allowed.includes(stored) ? stored : fallback
  } catch {
    return fallback
  }
}

function save(key: string, value: string, fallback: string) {
  try {
    if (value === fallback) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    // Not saved: the choice still applies until the page is closed.
  }
}

/** A choice kept in this browser and followed across tabs. */
function usePreference<T extends string>(key: string, allowed: readonly T[], fallback: T) {
  const [value, setValue] = useState<T>(() => read(key, allowed, fallback))

  useEffect(() => {
    const onStorage = (event: StorageEvent) => event.key === key && setValue(read(key, allowed, fallback))
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [key, allowed, fallback])

  const set = useCallback(
    (next: T) => {
      save(key, next, fallback)
      setValue(next)
    },
    [key, fallback],
  )

  return [value, set] as const
}

function applyMode(choice: ThemeChoice) {
  const dark = choice === 'dark' || (choice === 'system' && darkQuery.matches)
  document.documentElement.classList.toggle('dark', dark)
}

/** Light, dark or follow the system. */
export function useTheme() {
  const [choice, setTheme] = usePreference('viewflare-theme', THEMES, 'system')

  useEffect(() => {
    applyMode(choice)
    if (choice !== 'system') return
    const onChange = () => applyMode('system')
    darkQuery.addEventListener('change', onChange)
    return () => darkQuery.removeEventListener('change', onChange)
  }, [choice])

  return { choice, setTheme }
}

/** The accent colour of the sidebar, buttons and focus ring. */
export function usePalette() {
  const [palette, setPalette] = usePreference('viewflare-palette', PALETTES, 'marigold')

  useEffect(() => {
    document.documentElement.dataset.palette = palette
  }, [palette])

  return { palette, setPalette }
}

/** Poster titles (condensed, uppercase) or plain titles in the interface font. */
export function useTitleStyle() {
  const [titleStyle, setTitleStyle] = usePreference('viewflare-titles', TITLE_STYLES, 'poster')

  useEffect(() => {
    document.documentElement.dataset.titles = titleStyle
  }, [titleStyle])

  return { titleStyle, setTitleStyle }
}
