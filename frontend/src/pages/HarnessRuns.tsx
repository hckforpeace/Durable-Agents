import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router'
import { api } from '../api'
import { Empty, Failed, Loading, Panel, StatusBadge, timeAgo } from '../ui'

const button =
  'rounded-md border border-neutral-800 px-3 py-1.5 text-sm text-neutral-200 ' +
  'hover:bg-neutral-900 disabled:opacity-40'

export default function HarnessRuns() {
  const { harnessId } = useParams()
  const id = harnessId!
  const navigate = useNavigate()

  const harness = useQuery({ queryKey: ['harness', id], queryFn: () => api.getHarness(id) })
  const runs = useQuery({ queryKey: ['harness-runs', id], queryFn: () => api.listHarnessRuns(id) })

  const launch = useMutation({
    mutationFn: () => api.launchRun(id),
    onSuccess: (run) => navigate(`/harnesses/${id}/runs/${run.id}`),
  })

  if (harness.isPending || runs.isPending) return <Loading />
  if (harness.error) return <Failed error={harness.error} />
  if (runs.error) return <Failed error={runs.error} />

  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="min-w-0">
          <h1 className="text-lg font-medium">{harness.data.name}</h1>
          {harness.data.description && (
            <p className="mt-0.5 truncate text-sm text-neutral-500">{harness.data.description}</p>
          )}
        </div>

        <div className="flex gap-2">
          <Link to={`/harnesses/${id}/edit`} className={button}>
            Edit harness
          </Link>
          <button className={button} disabled={launch.isPending} onClick={() => launch.mutate()}>
            Launch
          </button>
        </div>
      </div>

      {launch.error && <Failed error={launch.error} />}

      {runs.data.length === 0 ? (
        <Empty title="No runs yet" hint="Launch this harness to start one." />
      ) : (
        <Panel>
          <ul className="divide-y divide-neutral-800">
            {runs.data.map((run) => (
              <li key={run.id}>
                <Link
                  to={`/harnesses/${id}/runs/${run.id}`}
                  className="flex items-center justify-between px-4 py-3 hover:bg-neutral-900"
                >
                  <span className="text-sm text-neutral-300">{timeAgo(run.created_at)}</span>
                  <StatusBadge status={run.status} />
                </Link>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </section>
  )
}
