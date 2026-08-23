import { z } from 'zod'
import { supabase } from './supabase'

// Every response is parsed rather than cast. `as Harness` would be a promise the compiler cannot
// keep: the backend is a separate process that can change under us, and a wrong shape should fail
// here with a clear message rather than three components later as an undefined property.

export const stepSchema = z.object({
  id: z.string(),
  position: z.number(),
  instructions: z.string(),
  tool_servers: z.array(z.string()),
  max_turns: z.number(),
})

export const harnessSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  model: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  steps: z.array(stepSchema),
})

export const runSchema = z.object({
  id: z.string(),
  harness_id: z.string().nullable(),
  workflow_id: z.string(),
  status: z.enum(['pending', 'running', 'paused', 'completed', 'failed', 'cancelled']),
  error: z.string().nullable(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  ended_at: z.string().nullable(),
})

export const runEventSchema = z.object({
  seq: z.number(),
  kind: z.string(),
  step_position: z.number().nullable(),
  payload: z.record(z.string(), z.unknown()),
  created_at: z.string(),
})

export const connectionSchema = z.object({
  provider: z.string(),
  email: z.string(),
  status: z.enum(['connected', 'broken']),
  error: z.string().nullable(),
  created_at: z.string(),
  last_refreshed_at: z.string().nullable(),
})

// Not decoration: this string is handed straight to window.location.assign.
export const authorizeUrlSchema = z.object({ authorize_url: z.url() })

export type Step = z.infer<typeof stepSchema>
export type Harness = z.infer<typeof harnessSchema>
export type Run = z.infer<typeof runSchema>
export type Connection = z.infer<typeof connectionSchema>
export type RunEvent = z.infer<typeof runEventSchema>
export type RunStatus = Run['status']

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function send(path: string, token: string | undefined, init?: RequestInit) {
  return fetch(`/api${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'content-type': 'application/json' } : {}),
      ...(token ? { authorization: `Bearer ${token}` } : {}),
    },
  })
}

async function request<T>(path: string, schema: z.ZodType<T>, init?: RequestInit): Promise<T> {
  const { data } = await supabase.auth.getSession()
  let response = await send(path, data.session?.access_token, init)

  // The access token is short-lived, and the client only refreshes it on its own schedule — a tab
  // left open past expiry sends a stale one. A single forced refresh distinguishes that from a
  // token that is genuinely no longer good; onAuthStateChange takes it from there on failure.
  if (response.status === 401) {
    const { data: refreshed } = await supabase.auth.refreshSession()
    if (refreshed.session) response = await send(path, refreshed.session.access_token, init)
  }

  if (!response.ok) {
    // FastAPI puts the reason in `detail`; fall back to the status text when the body is not JSON.
    const detail = await response
      .json()
      .then((body) => body?.detail)
      .catch(() => null)
    throw new ApiError(response.status, typeof detail === 'string' ? detail : response.statusText)
  }

  if (response.status === 204) return undefined as T
  return schema.parse(await response.json())
}

export type HarnessInput = {
  name: string
  description?: string
  model?: string | null
  steps: { instructions: string; tool_servers?: string[]; max_turns?: number }[]
}

export const api = {
  listHarnesses: () => request('/harnesses', z.array(harnessSchema)),
  getHarness: (id: string) => request(`/harnesses/${id}`, harnessSchema),
  createHarness: (body: HarnessInput) =>
    request('/harnesses', harnessSchema, { method: 'POST', body: JSON.stringify(body) }),
  updateHarness: (id: string, body: HarnessInput) =>
    request(`/harnesses/${id}`, harnessSchema, { method: 'PUT', body: JSON.stringify(body) }),
  deleteHarness: (id: string) =>
    request(`/harnesses/${id}`, z.undefined(), { method: 'DELETE' }),

  listToolServers: () => request('/tool-servers', z.array(z.string())),

  listConnections: () => request('/connections', z.array(connectionSchema)),
  startGmailConnect: () =>
    request('/connections/gmail/start', authorizeUrlSchema, { method: 'POST' }),
  disconnectGmail: () => request('/connections/gmail', z.undefined(), { method: 'DELETE' }),

  listRuns: () => request('/runs', z.array(runSchema)),
  listHarnessRuns: (harnessId: string) =>
    request(`/harnesses/${harnessId}/runs`, z.array(runSchema)),
  getRun: (id: string) => request(`/runs/${id}`, runSchema),
  launchRun: (harnessId: string, params: Record<string, unknown> = {}) =>
    request(`/harnesses/${harnessId}/runs`, runSchema, {
      method: 'POST',
      body: JSON.stringify({ params }),
    }),
  controlRun: (id: string, action: 'pause' | 'resume' | 'cancel') =>
    request(`/runs/${id}/${action}`, runSchema, { method: 'POST' }),

  // `after` is the highest seq already seen, so polling asks only for what is new.
  listRunEvents: (id: string, after: number) =>
    request(`/runs/${id}/events?after=${after}`, z.array(runEventSchema)),
}
