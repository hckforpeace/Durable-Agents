# Durable Agents

[![CI](https://github.com/hckforpeace/Durable-Agents/actions/workflows/ci.yml/badge.svg)](https://github.com/hckforpeace/Durable-Agents/actions/workflows/ci.yml)

A durable agent runtime.

You write a **harness** in the UI: an ordered list of plain-English steps, each with its own allowed
tools. Every step runs as a bounded agent loop inside a [Temporal](https://temporal.io) workflow.
That is what makes a run survive a crash. Kill the worker mid-flight, start it again, and it carries
on without redoing finished work.

Tools come from [MCP](https://modelcontextprotocol.io) servers. `filesystem` and `fetch` run as
worker subprocesses. `gmail` runs per user, behind a gateway.

![The harness list](images/harness-list.png)

## What a harness is

The unit you author is a **step**, not a prompt:

| | |
|---|---|
| `instructions` | what this step should achieve, in plain English |
| `tool_servers` | which MCP servers it may use, as a per-step allowlist |
| `max_turns` | how many model calls it may spend before being cut off |

A step ends when the model replies without asking for a tool, or when it runs out of turns. Only a
short **carry-over summary** crosses into the next step. A ten-step harness never accumulates ten
steps of context.

![Editing a harness: two steps, each with its own tool allowlist and turn budget](images/harness-editor.png)

## Watching a run

Every model turn and tool call lands on a timeline.

![The run list](images/run-list.png)

![A run timeline, numbered by `seq`](images/run-timeline.png)

A `record_event` activity writes these events to Postgres. The UI polls for anything newer than the
highest sequence it has seen. Temporal is never in the read path.

Pause and resume are Temporal **signals**, not database flags. A pause lands between turns. An
in-flight activity still finishes, because a request to a model cannot be un-sent.

## Architecture

```mermaid
flowchart LR
    UI["React SPA"]
    API["FastAPI"]
    DB[("Postgres")]
    TS["Temporal server"]
    LLM["Gemini"]
    GW["MCP gateway: gmail, per owner"]
    MCP["MCP subprocesses: filesystem, fetch"]

    subgraph W["Worker process"]
        WF["HarnessWorkflow: orchestration only"]
        ACT["Activities: all I/O"]
        WF -.->|"schedules"| ACT
    end

    UI -->|"HTTP + Supabase JWT"| API
    API -->|"harnesses, runs, connections, timeline"| DB
    API -->|"start, pause, resume, cancel"| TS
    TS -->|"task queue"| WF
    ACT --> LLM
    ACT --> MCP
    ACT --> GW
    GW --> DB
    ACT -->|"record_event"| DB
```

The dashed line is the important one. The workflow decides *what* happens next, and never does it
itself. Every model call, tool call and timeline write is an **activity**. That split is the whole
reason a run can be resumed.

## How a run executes

**Launching.** The workflow id comes from the `runs` row (`run-<uuid>`). A retried launch cannot
start a second execution, because Temporal rejects the duplicate id.

**Running.** The workflow fetches every tool schema once, then walks the steps:

```
for each step:
    open a transcript seeded with the instructions and the previous carry-over
    loop, up to max_turns:
        call the model with the step's allowed tools
        if it asked for no tools -> the step is done
        run each tool call in order, appending results
        truncate the transcript if it has grown too large
    summarise -> carry-over for the next step
```

**Surviving.** When a worker dies, another one replays the history. Replay re-runs the workflow
*code*, but every activity it reaches already has its result recorded. Nothing that happened
happens again.

## Design decisions

### Determinism is a constraint, not a style

Replay only works if the workflow makes the same decisions in the same order. Anything that could
answer differently moves into an activity:

- `seq` is counted by the workflow, never read from the database
- pause is signal-driven state, which `runs.status` merely mirrors
- tool schemas are fetched once and frozen, so a run resumed next week sees the tools it started
  with

### The timeline is a projection

`record_event` upserts `(run_id, seq)`. The unique constraint turns a repeated write into
`DO NOTHING`, because a repeat is never new information.

`seq` is dense, so `seq > <highest seen>` answers two questions at once: what is new, and the
guarantee that nothing was missed. That holds long after Temporal archives the history.

### At-least-once, and the window that stays open

Tool calls are keyed `{run_id}:{step_position}:{turn}:{model_tool_call_id}`. Every component comes
from workflow state, so a second attempt computes the same key and returns the first attempt's
result.

That narrows the window without closing it. The tool runs *before* its result is written, and
closing the gap would need a transaction no MCP server offers.
`test_a_tool_interrupted_mid_call_runs_again_which_is_at_least_once` pins the real behaviour.

### Continue-as-new

History eventually hits Temporal's cap. The workflow then restarts empty under the same id, with
handles and signals carrying across.

This happens between steps, the only place where state is small. Mid-step it would be the whole
transcript, which is precisely the unbounded thing being escaped.

### Two context bounds, neither of them a model call

The carry-over is the last assistant message, capped at 4000 characters. It is mechanical so that it
stays deterministic inside workflow code.

Within a step, tool results are blanked oldest-first past 200k characters. They are what explode.
They are replaced with a marker rather than removed, because every assistant `tool_call` must be
answered by a message carrying its id.

Both bounds are why `filesystem` matters. Bulk output belongs in a file, with the transcript
carrying only the path.

### Two classes of failure

A tool that *fails* returns an error for the model to correct. Raising would kill the step when the
agent could still try something else.

A tool that *cannot be reached* raises, which drops the session so the next attempt respawns it.

### Local MCP sessions belong to the worker

They are spawned once at boot, from binaries under `mcp-servers/` rather than `npx`. Stdout is the
JSON-RPC transport, and npm writes its install summary there.

Which servers exist is worker configuration. A harness stores only names, so credentials and the
sandbox root never reach the database or the browser.

### One model adapter, many providers

The Gemini adapter targets its OpenAI-compatible endpoint, so DeepSeek, Qwen, Groq, Ollama or
Mistral are a `base_url` away.

Rate limits are retried inside the activity. Letting a 429 escape would spend one of three Temporal
attempts on a two-second pause.

Tools are exposed as `server__tool`, with a double underscore. Those APIs allow only
`[a-zA-Z0-9_-]`, while MCP server names may contain hyphens.

## Per-user mail

A mailbox belongs to one person, so it cannot be a shared subprocess. Users connect Gmail by OAuth
and the API stores the encrypted refresh token.

![Connections: Gmail is connected by OAuth, per user](images/connections.png)

`gmail` routes to a gateway that pools one `email-agent-mcp` per **owner**, spawned lazily and
evicted when idle.

- **Access takes two layers.** A service token proves the caller is a worker. The owner is then
  derived from the **run**: name a live run, get only that run's owner. Finishing a run revokes the
  access it implied.
- **Credentials arrive as a private tmpfs** `EMAIL_AGENT_MCP_HOME`, mode `0700`, holding one token
  file and no send-allowlist. It is deleted on eviction.
- **The grant is refreshed before spawning.** A dead connection surfaces as `connection_broken` in
  the UI.
- **Only the read-only slice** of the server's 26 tools is exposed.

## Known limits

- **The idempotency window is real.** A crash between a tool running and its result being recorded
  repeats the side effect.
- **The filesystem sandbox is shared by every run on a worker.** Two runs writing `report.md`
  clobber each other. Mailboxes, unlike files, are per owner.
- **MCP sessions die with their process.** A resumed run gets fresh ones. That is safe only because
  these servers are stateless per call.
- **The 200k bound is a mitigation.** Only tool results are eligible, and truncation emits no
  timeline event, so a long step can quietly lose context.
- **The timeline is polled, not streamed.**
- **`max_turns` is the only cost ceiling.** No token budget, no spend cap, no run timeout.
- **One task queue, one worker pool.** Requests are authenticated and rows are owner-scoped, but
  there is no execution isolation between tenants.

## Getting started

Requirements: Python 3.12 (via [uv](https://docs.astral.sh/uv/)), Node 20+ with
[pnpm](https://pnpm.io), PostgreSQL 18, and the [Temporal CLI](https://docs.temporal.io/cli).

**Databases.** A `durable` role owning a dev and a test database:

```
createuser -s durable
createdb -O durable durable_agents_dev
make test-db                     # the test database
```

**Configuration.** Both files are copied from an example and then filled in:

```
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

`backend/.env` needs, beyond the defaults that already work locally:

| | |
|---|---|
| `SUPABASE_URL` | the project URL; tokens are verified against its published JWKS |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | OAuth client for the Gmail connection |
| `GEMINI_API_KEY` | without it there are no model calls |
| `TOKEN_ENCRYPTION_KEYS` | Fernet key; generate one with the command in the example file |
| `GATEWAY_SERVICE_TOKEN` | any random string, shared by the worker and the gateway |

`frontend/.env` needs the same Supabase project URL and its publishable key.

`GATEWAY_MCP_HOME_ROOT` defaults to `/dev/shm/durable-agents`. On a machine without `/dev/shm` —
macOS — point it at any directory the gateway can create private, `0700` subdirectories in.

**Install and migrate:**

```
make install                     # backend, frontend and MCP server dependencies
make migrate                     # apply the schema to durable_agents_dev
```

Then one process per terminal:

```
make temporal                    # Temporal + Web UI on :8233
make worker                      # workflows and activities
make api                         # FastAPI on :8000
make gateway                     # MCP gateway on :8100
make frontend                    # Vite on :5173
```

Everything runs natively. No containers are needed for development — see **Running in Docker** below
for the whole stack in one command.

```
make check                       # lint and unit tests (needs the test database)
make test-int                    # integration tests (needs Temporal and Postgres)
```

## Running in Docker

Four images, seven services. Requires Docker with the Compose v2 plugin.

```
cp backend/.env.example backend/.env       # the same two files as above
cp frontend/.env.example frontend/.env
make docker-up                             # build and start
make docker-logs
make docker-down
```

| | | |
|---|---|---|
| `postgres` | the database | `5433` |
| `temporal` | `server start-dev`, sqlite on a volume | `7233`, UI on `8233` |
| `migrate` | `alembic upgrade head`, then exits | |
| `api` | FastAPI | `8000` |
| `gateway` | the MCP gateway | internal only |
| `worker` | workflows, activities and the local MCP servers | |
| `frontend` | the built SPA behind nginx | `5173` |

The frontend is at **http://localhost:5173**, the Temporal UI at **http://localhost:8233**.

`api`, `gateway` and `worker` are one image with three commands. `migrate` runs once and the other
three wait for it to have *succeeded*, so nothing starts against a missing table.

The ports mirror the native stack on purpose: `8000` keeps the registered Google redirect URI
valid, and `5173` keeps `FRONTEND_URL` and the API's CORS origin valid. Postgres is the exception at
`5433`, since the host usually has its own on `5432`. Stop the native processes before bringing this
up.

nginx proxies `/api` to the API container, the same rewrite the Vite dev server does, so the browser
stays on one origin and CORS never enters the picture.

Secrets are read from `backend/.env` at runtime — the same file the native stack uses, not a copy.
Only the addresses that differ inside the network are overridden in `docker-compose.yml`. The two
`VITE_` values are different: Vite inlines them into the bundle, so they are **build** arguments,
which is why every `make docker-*` target passes `--env-file frontend/.env`.

`./sandbox` is bind-mounted into the worker, and the image runs as uid 1000 so that directory stays
writable without a chown.

### On a remote host

Every port is published on `127.0.0.1`, because a published port bypasses the host firewall —
Docker filters in `FORWARD`, not `INPUT`. To reach the stack from another machine, drop the prefix
in a `docker-compose.override.yml`:

```yaml
services:
  frontend:
    ports: ["5173:80"]
  api:
    ports: ["8000:8000"]
```

Three things then have to change, because OAuth bounces through the browser:

- `FRONTEND_URL` and `GOOGLE_REDIRECT_URI` in `backend/.env` must name the server, not `localhost`
- the new redirect URI has to be registered on the Google OAuth client, byte for byte
- `make docker-up` again — the `VITE_` values are baked in, so a changed Supabase project needs a
  rebuild, not a restart
