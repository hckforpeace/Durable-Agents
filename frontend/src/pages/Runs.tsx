import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api } from '../api'
import { Empty, Failed, Loading, Panel, StatusBadge } from '../ui'

export default function Runs() {
  const { data, isPending, error } = useQuery({ queryKey: ['runs'], queryFn: api.listRuns })

  if (isPending) return <Loading />
  if (error) return <Failed error={error} />

  return (
    <section className="space-y-4">
      <h1 className="text-lg font-medium">Runs</h1>

      {data.length === 0 ? (
        <Empty title="No runs yet" hint="Launch a harness to start one." />
      ) : (
        <Panel>
          <ul className="divide-y divide-neutral-800">
            {data.map((run) => (
              <li key={run.id}>
                <Link
                  to={`/runs/${run.id}`}
                  className="flex items-center justify-between px-4 py-3 hover:bg-neutral-900"
                >
                  <span className="font-mono text-sm text-neutral-400">{run.workflow_id}</span>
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
