import { createContext, useContext } from 'react'

import type { Session } from '@/lib/api'

/** The signed-in person; null in local mode, where nothing about accounts shows. */
export const SignedInUser = createContext<Session['user']>(null)

/** Whether this server shows its public pages (privacy, terms): the app then links to them. */
export const PublicPages = createContext(false)

/** A person invited to someone else's ViewFlare: the server's own settings are not theirs. */
export function useIsGuest(): boolean {
  return useContext(SignedInUser)?.is_owner === false
}
