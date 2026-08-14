import { useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router'
import { useSession } from '../auth'
import { supabase } from '../supabase'
import { Failed, Loading } from '../ui'

type Mode = 'sign-in' | 'sign-up'

// This page renders outside Layout, which is where the rest of the app gets its dark background and
// text colour from — so it has to set both itself, or the inputs are dark boxes on a white page.
const inputClass =
  'w-full rounded-md border border-neutral-700 bg-neutral-900 px-3 py-2 text-sm text-neutral-100 ' +
  'placeholder:text-neutral-500 focus:border-neutral-500 focus:outline-none'

export default function Login() {
  const session = useSession()
  const location = useLocation() as { state?: { from?: string } }
  const [mode, setMode] = useState<Mode>('sign-in')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [sent, setSent] = useState(false)

  // Shown under the field as you type, but only once there is something to be wrong about: warning
  // that an empty box does not match what was typed above is noise, not help.
  const mismatch = mode === 'sign-up' && confirmation !== '' && confirmation !== password

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(null)

    if (mode === 'sign-up' && password !== confirmation) {
      return setError('The passwords do not match')
    }

    setPending(true)

    const { data, error } =
      mode === 'sign-in'
        ? await supabase.auth.signInWithPassword({ email, password })
        : await supabase.auth.signUp({ email, password })

    setPending(false)
    if (error) return setError(error.message)
    // Sign-up returns a user but no session when the project confirms email addresses. Nothing is
    // wrong and nothing is signed in — the link has to be clicked first, so say so.
    if (!data.session) setSent(true)
  }

  if (session) return <Navigate to={location.state?.from ?? '/'} replace />

  return (
    <div className="min-h-screen bg-neutral-950 text-neutral-100">
      <div className="mx-auto flex min-h-screen max-w-sm flex-col justify-center px-6">
        {session === undefined ? (
          <Loading />
        ) : (
          <>
            <h1 className="text-lg font-medium">Durable Agents</h1>
            <p className="mt-1 text-sm text-neutral-400">
              {mode === 'sign-in' ? 'Sign in to your harnesses.' : 'Create an account.'}
            </p>

            <form onSubmit={submit} className="mt-6 space-y-3">
              <input
                type="email"
                required
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={inputClass}
              />
              <input
                type="password"
                required
                minLength={6}
                autoComplete={mode === 'sign-in' ? 'current-password' : 'new-password'}
                placeholder="Password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={inputClass}
              />

              {mode === 'sign-up' && (
                <div>
                  <input
                    type="password"
                    required
                    minLength={6}
                    autoComplete="new-password"
                    placeholder="Confirm password"
                    value={confirmation}
                    onChange={(e) => setConfirmation(e.target.value)}
                    className={mismatch ? `${inputClass} border-red-800` : inputClass}
                  />
                  {mismatch && (
                    <p className="mt-1 text-sm text-red-300">The passwords do not match</p>
                  )}
                </div>
              )}

              {error && <Failed error={new Error(error)} />}
              {sent && (
                <p className="rounded-md border border-neutral-800 px-3 py-2 text-sm text-neutral-400">
                  Check your email for a confirmation link, then sign in.
                </p>
              )}

              <button
                type="submit"
                disabled={pending || mismatch}
                className="w-full rounded-md bg-neutral-100 px-3 py-2 text-sm font-medium text-neutral-900 hover:bg-white disabled:opacity-50"
              >
                {pending ? 'Working…' : mode === 'sign-in' ? 'Sign in' : 'Sign up'}
              </button>
            </form>

            <button
              type="button"
              onClick={() => {
                setMode(mode === 'sign-in' ? 'sign-up' : 'sign-in')
                setConfirmation('')
                setError(null)
                setSent(false)
              }}
              className="mt-4 text-sm text-neutral-500 hover:text-neutral-300"
            >
              {mode === 'sign-in' ? 'No account? Sign up' : 'Already have an account? Sign in'}
            </button>
          </>
        )}
      </div>
    </div>
  )
}
