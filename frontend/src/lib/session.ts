import { createContext } from 'react'

import type { Session } from '@/lib/api'

/** The signed-in person; null in local mode, where nothing about accounts shows. */
export const SignedInUser = createContext<Session['user']>(null)
