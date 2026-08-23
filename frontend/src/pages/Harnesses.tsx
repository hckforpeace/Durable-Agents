import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router'
import { api } from '../api'
import { Empty, Failed, Loading, Panel } from '../ui'

export default function Harnesses() {
  const navigate = useNavigate()
  const { data, isPending, error } = useQuery({
    queryKey: ['harnesses'],
    queryFn: api.listHarnesses,
  })

  // Launching navigates straight to the timeline: the run is already executing by the time the
  // response lands, so anywhere else would be showing the user a stale page.
  const launch = useMutation({
    mutationFn: (harnessId: string) => api.launchRun(harnessId),
    onSuccess: (run, harnessId) => navigate(`/harnesses/${harnessId}/runs/${run.id}`),
  })

  if (isPending) return <Loading />
  if (error) return <Failed error={error} />

  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-medium">Harnesses</h1>
        <Link
          to="/harnesses/new"
          className="rounded-md bg-neutral-100 px-3 py-1.5 text-sm font-medium text-neutral-900"
        >
          New harness
        </Link>
      </div>

      {launch.error && <Failed error={launch.error} />}

      {data.length === 0 ? (
        <Empty title="No harnesses yet" hint="A harness is a name and an ordered list of steps." />
      ) : (
        <Panel>
          <ul className="divide-y divide-neutral-800">
            {data.map((harness) => (
              <li key={harness.id} className="flex items-center gap-4 px-4 py-3 hover:bg-neutral-900">
                <Link to={`/harnesses/${harness.id}`} className="min-w-0 flex-1">
                  <span>{harness.name}</span>
                </Link>
                <span className="text-sm text-neutral-500">
                  {harness.steps.length} step{harness.steps.length === 1 ? '' : 's'}
                </span>
                <button
                  onClick={() => launch.mutate(harness.id)}
                  disabled={launch.isPending}
                  className="rounded-md border border-neutral-700 px-2.5 py-1 text-sm text-neutral-200 hover:bg-neutral-800 disabled:opacity-40"
                >
                  Launch
                </button>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </section>
  )
}
