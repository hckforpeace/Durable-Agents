import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api } from '../api'
import { Empty, Failed, Loading, Panel } from '../ui'

export default function Harnesses() {
  const { data, isPending, error } = useQuery({
    queryKey: ['harnesses'],
    queryFn: api.listHarnesses,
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

      {data.length === 0 ? (
        <Empty title="No harnesses yet" hint="A harness is a name and an ordered list of steps." />
      ) : (
        <Panel>
          <ul className="divide-y divide-neutral-800">
            {data.map((harness) => (
              <li key={harness.id}>
                <Link
                  to={`/harnesses/${harness.id}`}
                  className="flex items-baseline justify-between px-4 py-3 hover:bg-neutral-900"
                >
                  <span>{harness.name}</span>
                  <span className="text-sm text-neutral-500">
                    {harness.steps.length} step{harness.steps.length === 1 ? '' : 's'}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </section>
  )
}
