import { useQuery, useQueryClient } from '@tanstack/react-query'
import { NavLink, Outlet } from 'react-router'
import { api } from './api'
import { useSession } from './auth'
import { supabase } from './supabase'

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm transition-colors ${
    isActive ? 'bg-neutral-800 text-neutral-100' : 'text-neutral-400 hover:text-neutral-200'
  }`

export default function Layout() {
  const session = useSession()
  const queryClient = useQueryClient()
  const { data: connections } = useQuery({
    queryKey: ['connections'],
    queryFn: api.listConnections,
  })
  // A connection expires after seven days. Without something visible here the first sign of that is
  // a failed run, which is the whole thing this dot exists to avoid.
  const broken = connections?.some((c) => c.status === 'broken') ?? false

  // Cached harnesses and runs belong to whoever was signed in. Without this, the next user to sign
  // in on this browser is shown the previous one's data until every query refetches.
  async function signOut() {
    await supabase.auth.signOut()
    queryClient.clear()
  }

  return (
    <div className="min-h-screen bg-neutral-950 text-neutral-100">
      <header className="border-b border-neutral-800">
        <div className="mx-auto flex max-w-5xl items-center gap-6 px-6 py-4">
          <span className="font-semibold tracking-tight">Durable Agents</span>
          <nav className="flex gap-1">
            <NavLink to="/" end className={linkClass}>
              Harnesses
            </NavLink>
            <NavLink to="/runs" className={linkClass}>
              Runs
            </NavLink>
          </nav>

          <div className="ml-auto flex items-center gap-3 text-sm text-neutral-500">
            <span>{session?.user.email}</span>
            <NavLink
              to="/settings/connections"
              className={({ isActive }) =>
                `flex items-center gap-1.5 ${isActive ? 'text-neutral-200' : 'hover:text-neutral-200'}`
              }
            >
              Connections
              {broken && <span className="h-1.5 w-1.5 rounded-full bg-red-500" />}
            </NavLink>
            <button type="button" onClick={signOut} className="hover:text-neutral-200">
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-8">
        <Outlet />
      </main>
    </div>
  )
}
