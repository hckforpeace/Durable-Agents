import type { Session } from '@supabase/supabase-js'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { supabase } from './supabase'
import { Loading } from './ui'

// One source of truth for the session: the Supabase client. It persists the session, refreshes the
// access token in the background and reports both through onAuthStateChange, so this holds no
// timers and no copy of the token — `undefined` means "not asked yet", `null` means signed out.

const SessionContext = createContext<Session | null | undefined>(undefined)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null | undefined>(undefined)

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => setSession(data.session))
    const { data } = supabase.auth.onAuthStateChange((_event, next) => setSession(next))
    return () => data.subscription.unsubscribe()
  }, [])

  return <SessionContext value={session}>{children}</SessionContext>
}

export function useSession() {
  return useContext(SessionContext)
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const session = useSession()
  const location = useLocation()

  // Waiting on getSession, not signed out: redirecting here would bounce every reload to the login
  // page before the stored session has been read back.
  if (session === undefined) return <Loading />
  if (session === null) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return <>{children}</>
}
