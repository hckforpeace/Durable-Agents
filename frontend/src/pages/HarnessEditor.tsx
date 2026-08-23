import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { api, type HarnessInput } from '../api'
import { Failed, Loading } from '../ui'

type DraftStep = { instructions: string; tool_servers: string[]; max_turns: number }

const blankStep = (): DraftStep => ({ instructions: '', tool_servers: [], max_turns: 10 })

const field =
  'w-full rounded-md border border-neutral-800 bg-neutral-900 px-3 py-2 text-sm ' +
  'placeholder:text-neutral-600 focus:border-neutral-600 focus:outline-none'

export default function HarnessEditor() {
  const { harnessId } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const editing = harnessId !== undefined

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [steps, setSteps] = useState<DraftStep[]>([blankStep()])

  const servers = useQuery({ queryKey: ['tool-servers'], queryFn: api.listToolServers })
  const connections = useQuery({ queryKey: ['connections'], queryFn: api.listConnections })

  // Hardcoding the one connection-backed server rather than widening /tool-servers to say which
  // ones need connecting: that response is a bare list of names, and one flag is not worth the
  // churn while there is exactly one such server.
  const gmailConnected = connections.data?.some(
    (c) => c.provider === 'gmail' && c.status === 'connected',
  )
  const existing = useQuery({
    queryKey: ['harness', harnessId],
    queryFn: () => api.getHarness(harnessId!),
    enabled: editing,
  })

  // The form is uncontrolled by the server after the first load: typing must not be overwritten by
  // a refetch, so the fetched harness seeds the draft once rather than driving it.
  useEffect(() => {
    if (!existing.data) return
    setName(existing.data.name)
    setDescription(existing.data.description)
    setSteps(
      existing.data.steps.map((s) => ({
        instructions: s.instructions,
        tool_servers: s.tool_servers,
        max_turns: s.max_turns,
      })),
    )
  }, [existing.data])

  const save = useMutation({
    mutationFn: (body: HarnessInput) =>
      editing ? api.updateHarness(harnessId!, body) : api.createHarness(body),
    onSuccess: async (harness) => {
      await queryClient.invalidateQueries({ queryKey: ['harnesses'] })
      navigate(`/harnesses/${harness.id}/edit`)
    },
  })

  const remove = useMutation({
    mutationFn: () => api.deleteHarness(harnessId!),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['harnesses'] })
      navigate('/')
    },
  })

  const updateStep = (index: number, patch: Partial<DraftStep>) =>
    setSteps((current) => current.map((s, i) => (i === index ? { ...s, ...patch } : s)))

  // Position is never stored in the draft: it is the array index, so moving a step is a swap and
  // the API renumbers on save. Nothing can end up with a gap or a duplicate.
  const move = (index: number, by: number) =>
    setSteps((current) => {
      const target = index + by
      if (target < 0 || target >= current.length) return current
      const next = [...current]
      ;[next[index], next[target]] = [next[target], next[index]]
      return next
    })

  const toggleServer = (index: number, server: string) =>
    updateStep(index, {
      tool_servers: steps[index].tool_servers.includes(server)
        ? steps[index].tool_servers.filter((s) => s !== server)
        : [...steps[index].tool_servers, server],
    })

  const complete = name.trim() !== '' && steps.every((s) => s.instructions.trim() !== '')

  if (editing && existing.isPending) return <Loading />
  if (editing && existing.error) return <Failed error={existing.error} />

  return (
    <form
      className="space-y-6"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate({ name: name.trim(), description: description.trim(), steps })
      }}
    >
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-medium">{editing ? 'Edit harness' : 'New harness'}</h1>
        {editing && (
          <button
            type="button"
            onClick={() => remove.mutate()}
            className="text-sm text-red-400 hover:text-red-300"
          >
            Delete
          </button>
        )}
      </div>

      {save.error && <Failed error={save.error} />}

      <div className="space-y-3">
        <input
          className={field}
          placeholder="Name"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <textarea
          className={`${field} min-h-16 resize-y`}
          placeholder="Description (optional)"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>

      <div className="space-y-3">
        {steps.map((step, index) => (
          <div key={index} className="rounded-lg border border-neutral-800 bg-neutral-900/40 p-4">
            <div className="mb-3 flex items-center justify-between text-sm text-neutral-400">
              <span>Step {index + 1}</span>
              <div className="flex items-center gap-3">
                <button type="button" onClick={() => move(index, -1)} disabled={index === 0}>
                  ↑
                </button>
                <button
                  type="button"
                  onClick={() => move(index, 1)}
                  disabled={index === steps.length - 1}
                >
                  ↓
                </button>
                {steps.length > 1 && (
                  <button
                    type="button"
                    className="text-red-400 hover:text-red-300"
                    onClick={() => setSteps(steps.filter((_, i) => i !== index))}
                  >
                    Remove
                  </button>
                )}
              </div>
            </div>

            <textarea
              className={`${field} min-h-24 resize-y`}
              placeholder="What should the agent do in this step?"
              value={step.instructions}
              onChange={(event) => updateStep(index, { instructions: event.target.value })}
            />

            <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
              <div className="flex flex-wrap gap-3">
                {(servers.data ?? []).map((server) => (
                  <label key={server} className="flex items-center gap-1.5 text-neutral-300">
                    <input
                      type="checkbox"
                      checked={step.tool_servers.includes(server)}
                      onChange={() => toggleServer(index, server)}
                    />
                    {server}
                    {/* The checkbox stays enabled: authoring a harness before connecting Gmail is
                        legitimate, and the run is what fails if it is still not connected. */}
                    {server === 'gmail' && connections.isSuccess && !gmailConnected && (
                      <Link
                        to="/settings/connections"
                        className="text-xs text-amber-400 hover:text-amber-300"
                      >
                        not connected
                      </Link>
                    )}
                  </label>
                ))}
              </div>
              <label className="ml-auto flex items-center gap-2 text-neutral-400">
                Max turns
                <input
                  type="number"
                  min={1}
                  max={50}
                  className="w-16 rounded-md border border-neutral-800 bg-neutral-900 px-2 py-1"
                  value={step.max_turns}
                  onChange={(event) =>
                    updateStep(index, { max_turns: Number(event.target.value) || 1 })
                  }
                />
              </label>
            </div>
          </div>
        ))}
      </div>

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => setSteps([...steps, blankStep()])}
          className="rounded-md border border-neutral-800 px-3 py-1.5 text-sm text-neutral-300 hover:bg-neutral-900"
        >
          Add step
        </button>
        <button
          type="submit"
          disabled={!complete || save.isPending}
          className="rounded-md bg-neutral-100 px-3 py-1.5 text-sm font-medium text-neutral-900 disabled:opacity-40"
        >
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
      </div>
    </form>
  )
}
