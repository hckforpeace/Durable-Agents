import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowBigLeft, ChevronRight } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, type RunEvent } from '../api'
import { Failed, Loading, Panel, StatusBadge } from '../ui'

const ACTIVE = ['pending', 'running', 'paused']

const button =
  'rounded-md border border-neutral-800 px-3 py-1.5 text-sm text-neutral-200 ' +
  'hover:bg-neutral-900 disabled:opacity-40'

function describe(event: RunEvent): { label: string; detail?: string } {
  const p = event.payload as Record<string, unknown>
  switch (event.kind) {
    case 'run.started':
      return { label: 'Run started', detail: `${p.steps} steps` }
    case 'step.started':
      return { label: `Step ${(event.step_position ?? 0) + 1} started`, detail: String(p.instructions ?? '') }
    case 'model.responded':
      return {
        label: `Model responded (turn ${p.turn})`,
        detail: Array.isArray(p.tool_calls) && p.tool_calls.length > 0
          ? `asked for ${(p.tool_calls as string[]).join(', ')}`
          : String(p.content ?? ''),
      }
    case 'tool.called':
      return {
        label: `${p.is_error ? 'Tool failed' : 'Tool called'}: ${p.name}`,
        detail: JSON.stringify(p.arguments),
      }
    case 'step.finished':
      return { label: `Step ${(event.step_position ?? 0) + 1} finished`, detail: String(p.summary ?? '') }
    case 'run.paused':
      return { label: 'Paused' }
    case 'run.resumed':
      return { label: 'Resumed' }
    case 'run.continued':
      return { label: 'History handed over', detail: `continued as new after ${p.history_length} events` }
    case 'run.finished':
      return { label: 'Run finished', detail: String(p.final_summary ?? '') }
    default:
      return { label: event.kind }
  }
}

export default function RunTimeline() {
  const { runId, harnessId } = useParams()
  const id = runId!
  const queryClient = useQueryClient()

  // Events accumulate here rather than being refetched. The cursor is a ref so that advancing it
  // does not re-render or re-key the query: each poll asks only for what arrived since.
  const [events, setEvents] = useState<RunEvent[]>([])
  const [expanded, setExpanded] = useState<Set<number>>(new Set())
  const cursor = useRef(0)

  const toggle = (seq: number) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(seq)) next.add(seq)
      return next
    })

  const run = useQuery({
    queryKey: ['run', id],
    queryFn: () => api.getRun(id),
    refetchInterval: (query) => (ACTIVE.includes(query.state.data?.status ?? '') ? 1000 : false),
  })

  const active = ACTIVE.includes(run.data?.status ?? '')

  const timeline = useQuery({
    queryKey: ['run-events', id],
    queryFn: async () => {
      const batch = await api.listRunEvents(id, cursor.current)
      if (batch.length > 0) {
        // Two fetches can be in flight with the same cursor: refetch() cancels the observer but
        // not the request already running, so the run-finished batch can arrive twice. The cursor
        // only ever moves forward and the append drops seqs already held.
        cursor.current = Math.max(cursor.current, batch[batch.length - 1].seq)
        setEvents((current) => {
          const seen = new Set(current.map((e) => e.seq))
          const fresh = batch.filter((e) => !seen.has(e.seq))
          return fresh.length > 0 ? [...current, ...fresh] : current
        })
      }
      return batch
    },
    refetchInterval: active ? 1000 : false,
  })

  // The status flips to a terminal value on its own poll, which stops the timeline poll — but the
  // last events may have been written between the two. One more fetch after the run ends closes
  // that gap, and it is safe precisely because the cursor makes a refetch return only what is new.
  const { refetch } = timeline
  useEffect(() => {
    if (!active) refetch()
  }, [active, refetch])

  const control = useMutation({
    mutationFn: (action: 'pause' | 'resume' | 'cancel') => api.controlRun(id, action),
    onSuccess: (updated) => queryClient.setQueryData(['run', id], updated),
  })

  if (run.isPending) return <Loading />
  if (run.error) return <Failed error={run.error} />

  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          {harnessId && (
            <Link
              to={`/harnesses/${harnessId}`}
              aria-label="Back to the harness's runs"
              className="text-neutral-500 hover:text-neutral-200"
            >
              <ArrowBigLeft size={18} />
            </Link>
          )}
          <h1 className="font-mono text-sm text-neutral-400">{run.data.workflow_id}</h1>
          <StatusBadge status={run.data.status} />
        </div>

        <div className="flex gap-2">
          <button
            className={button}
            disabled={run.data.status !== 'running' || control.isPending}
            onClick={() => control.mutate('pause')}
          >
            Pause
          </button>
          <button
            className={button}
            disabled={run.data.status !== 'paused' || control.isPending}
            onClick={() => control.mutate('resume')}
          >
            Resume
          </button>
          <button
            className={button}
            disabled={!active || control.isPending}
            onClick={() => control.mutate('cancel')}
          >
            Cancel
          </button>
        </div>
      </div>

      {run.data.error && <Failed error={new Error(run.data.error)} />}
      {control.error && <Failed error={control.error} />}

      <Panel>
        {events.length === 0 ? (
          <p className="px-4 py-8 text-center text-sm text-neutral-500">Waiting for the worker…</p>
        ) : (
          <ol className="divide-y divide-neutral-800">
            {events.map((event) => {
              const { label, detail } = describe(event)
              const open = expanded.has(event.seq)
              return (
                <li key={event.seq}>
                  <button
                    type="button"
                    aria-expanded={open}
                    onClick={() => toggle(event.seq)}
                    className="flex w-full gap-4 px-4 py-3 text-left hover:bg-neutral-900"
                  >
                    <span className="w-8 shrink-0 font-mono text-xs text-neutral-600">
                      {event.seq}
                    </span>
                    <ChevronRight
                      size={14}
                      className={`mt-0.5 shrink-0 text-neutral-600 transition-transform ${open ? 'rotate-90' : ''}`}
                    />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm text-neutral-200">{label}</p>
                      {detail && (
                        <p
                          className={
                            open
                              ? 'mt-0.5 whitespace-pre-wrap break-words text-sm text-neutral-400'
                              : 'mt-0.5 truncate text-sm text-neutral-500'
                          }
                        >
                          {detail}
                        </p>
                      )}
                    </div>
                  </button>
                  {open && (
                    <pre className="mx-4 mb-3 max-h-96 overflow-auto rounded-md bg-neutral-950 p-3 font-mono text-xs text-neutral-400">
                      {JSON.stringify(event.payload, null, 2)}
                    </pre>
                  )}
                </li>
              )
            })}
          </ol>
        )}
      </Panel>
    </section>
  )
}
