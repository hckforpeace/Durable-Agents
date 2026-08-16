import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import { api } from '../api'
import { Empty, Failed, Loading, Panel } from '../ui'

const outcomes: Record<string, { text: string; className: string }> = {
  connected: {
    text: 'Gmail connected.',
    className: 'border-emerald-900/60 bg-emerald-950/30 text-emerald-200',
  },
  denied: {
    text: 'You declined the Google consent screen, so nothing was connected.',
    className: 'border-amber-900/60 bg-amber-950/30 text-amber-200',
  },
  error: {
    text: 'Connecting to Gmail failed. Try again.',
    className: 'border-red-900/60 bg-red-950/30 text-red-200',
  },
}

export default function Connections() {
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const { data, isPending, error } = useQuery({
    queryKey: ['connections'],
    queryFn: api.listConnections,
  })

  // The callback only sends back a word to pick a banner with; the card below is rendered from the
  // authenticated read, never from the query string.
  const outcome = outcomes[params.get('gmail') ?? '']

  const connect = useMutation({
    mutationFn: api.startGmailConnect,
    // A top-level navigation, never a popup or an iframe: Google refuses to render its consent
    // screen framed.
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
  })

  const disconnect = useMutation({
    mutationFn: api.disconnectGmail,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['connections'] }),
  })

  if (isPending) return <Loading />
  if (error) return <Failed error={error} />

  const gmail = data.find((c) => c.provider === 'gmail')

  return (
    <section className="space-y-4">
      <h1 className="text-lg font-medium">Connections</h1>

      {outcome && (
        <div
          className={`flex items-center justify-between rounded-lg border px-4 py-3 text-sm ${outcome.className}`}
        >
          <span>{outcome.text}</span>
          <button
            type="button"
            onClick={() => setParams({}, { replace: true })}
            className="opacity-60 hover:opacity-100"
          >
            Dismiss
          </button>
        </div>
      )}

      {connect.error && <Failed error={connect.error} />}
      {disconnect.error && <Failed error={disconnect.error} />}

      {!gmail ? (
        <Empty
          title="Gmail is not connected"
          hint="Connect it to let a harness step read your mail."
        >
          <button
            type="button"
            onClick={() => connect.mutate()}
            disabled={connect.isPending}
            className="mt-4 rounded-md bg-neutral-100 px-3 py-1.5 text-sm font-medium text-neutral-900 hover:bg-white disabled:opacity-50"
          >
            Connect Gmail
          </button>
        </Empty>
      ) : (
        <Panel>
          <div className="flex items-center justify-between px-4 py-4">
            <div className="space-y-1">
              <p className="text-sm">
                Gmail <span className="text-neutral-400">— {gmail.email}</span>
              </p>
              {gmail.status === 'broken' ? (
                <p className="text-sm text-red-300">{gmail.error ?? 'Reconnect required'}</p>
              ) : (
                <p className="text-sm text-neutral-500">Read-only access to your mail.</p>
              )}
            </div>

            <div className="flex items-center gap-2">
              {/* Connect and reconnect are one flow with two labels, mirroring the backend. */}
              {gmail.status === 'broken' && (
                <button
                  type="button"
                  onClick={() => connect.mutate()}
                  disabled={connect.isPending}
                  className="rounded-md bg-neutral-100 px-3 py-1.5 text-sm font-medium text-neutral-900 hover:bg-white disabled:opacity-50"
                >
                  Reconnect Gmail
                </button>
              )}
              <button
                type="button"
                onClick={() => disconnect.mutate()}
                disabled={disconnect.isPending}
                className="rounded-md border border-neutral-700 px-3 py-1.5 text-sm text-neutral-300 hover:bg-neutral-800 disabled:opacity-50"
              >
                Disconnect
              </button>
            </div>
          </div>

          {/* Without this the 7-day expiry gets filed as a bug rather than as the testing-mode
              behaviour it is. */}
          <p className="border-t border-neutral-800 px-4 py-3 text-xs text-neutral-500">
            Google keeps this app in testing mode, so the connection expires after 7 days and will
            need reconnecting.
          </p>
        </Panel>
      )}
    </section>
  )
}
