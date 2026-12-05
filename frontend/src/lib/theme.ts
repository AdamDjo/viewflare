import { useCallback, useEffect, useState } from 'react'

export type ThemeChoice = 'light' | 'dark' | 'system'

const STORAGE_KEY = 'viewflare-theme'
const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')

// Storage can be blocked (strict privacy settings): fall back to the system theme.
function readChoice(): ThemeChoice {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    return stored === 'light' || stored === 'dark' ? stored : 'system'
  } catch {
    return 'system'
  }
}

function saveChoice(choice: ThemeChoice) {
  try {
    if (choice === 'system') localStorage.removeItem(STORAGE_KEY)
    else localStorage.setItem(STORAGE_KEY, choice)
  } catch {
    // Not saved: the choice still applies until the page is closed.
  }
}

function apply(choice: ThemeChoice) {
  const dark = choice === 'dark' || (choice === 'system' && darkQuery.matches)
  document.documentElement.classList.toggle('dark', dark)
}

/** Light, dark or follow the system; the choice is kept in this browser. */
export function useTheme() {
  const [choice, setChoice] = useState<ThemeChoice>(readChoice)

  useEffect(() => {
    apply(choice)
    if (choice !== 'system') return
    const onChange = () => apply('system')
    darkQuery.addEventListener('change', onChange)
    return () => darkQuery.removeEventListener('change', onChange)
  }, [choice])

  // Follow a change made in another tab.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => event.key === STORAGE_KEY && setChoice(readChoice())
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const setTheme = useCallback((next: ThemeChoice) => {
    saveChoice(next)
    setChoice(next)
  }, [])

  return { choice, setTheme }
}
