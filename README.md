# Durable Agents

[![CI](https://github.com/hckforpeace/Durable-Agents/actions/workflows/ci.yml/badge.svg)](https://github.com/hckforpeace/Durable-Agents/actions/workflows/ci.yml)

A durable agent runtime. You write a **harness** in the UI — a name and an ordered list of
plain-English steps, each with its own allowed tools — and run it. Each step is a bounded agent loop
running inside a [Temporal](https://temporal.io) workflow, so a run survives crashes: kill the worker
mid-flight, start it again, and it carries on without redoing completed work.

Tools come from [MCP](https://modelcontextprotocol.io) servers over stdio, spawned as child
processes by the worker.

## What a harness is

The unit you author is a **step**, not a prompt. A harness is an ordered list of them:

| | |
|---|---|
| `instructions` | what this step should achieve, in plain English |
| `tool_servers` | which MCP servers this step is allowed to use — an allowlist, per step |
| `max_turns` | how many model calls this step may spend before it is cut off |

A step ends when the model replies without asking for a tool, or when it runs out of turns. What
crosses into the next step is a short **carry-over summary**, not the transcript — so a ten-step
harness does not accumulate ten steps of context.

## Architecture

```mermaid
flowchart LR
    UI["React SPA"]
    API["FastAPI"]
    DB[("Postgres")]
    TS["Temporal server"]
    LLM["Gemini"]
    MCP["MCP servers: filesystem, fetch"]

    subgraph W["Worker process"]
        WF["HarnessWorkflow: orchestration only"]
        ACT["Activities: all I/O"]
        WF -.->|"schedules"| ACT
    end

    UI -->|"HTTP"| API
    API -->|"harnesses, runs, poll timeline"| DB
    API -->|"start, pause, resume, cancel"| TS
    TS -->|"task queue"| WF
    ACT --> LLM
    ACT --> MCP
    ACT -->|"record_event"| DB
```

The dashed line is the important one. The workflow decides *what* happens next; it never performs
the action itself. Every model call, tool call and timeline write is an **activity** — and that
split is the whole reason a run can be resumed.

## How it works

**Launching.** The API writes a `runs` row, derives the workflow id from it (`run-<uuid>`), commits,
then starts the workflow. Deriving the id means a retried launch cannot start a second execution:
Temporal rejects a duplicate id while one is running.

**Running.** The workflow fetches every tool schema once, then walks the steps:

```
for each step:
    open a transcript seeded with the instructions and the previous carry-over
    loop, up to max_turns:
        call the model with the step's allowed tools
        if it asked for no tools -> the step is done
        run each tool call, in order, appending results to the transcript
        truncate the transcript if it has grown too large
    summarise -> carry-over for the next step
```

**Watching.** The workflow emits timeline events — `run.started`, `step.started`,
`model.responded`, `tool.called`, `step.finished`, `run.paused`, `run.finished` — through a
`record_event` activity that writes them to Postgres. The UI polls for events newer than the highest
sequence number it has seen. Temporal is never in the read path.

**Controlling.** Pause and resume are Temporal **signals**, not database flags. A pause takes effect
between turns; an activity already in flight is allowed to finish, because an HTTP request to a model
cannot be un-sent.

**Surviving.** When the worker dies, Temporal hands the run to another one, which rebuilds the
workflow's state by replaying its recorded history. Replay re-runs the workflow *code*, but every
activity it reaches has its result already in the history, so nothing that already happened happens
again.

## Design decisions

### Determinism is a constraint, not a style

Replay only works if the workflow, re-run from scratch, makes the same decisions in the same order.
Anything that could answer differently the second time has to move into an activity, where its result
is recorded once. Three places where that changed the obvious design:

- **Timeline sequence numbers are assigned by the workflow, not the database.** The obvious
  implementation reads `max(seq) + 1` from Postgres. That is non-deterministic — a replay would read
  a different number and write duplicate rows. Instead the workflow counts, so a replayed event
  carries the number it carried the first time.
- **Pause lives in workflow state driven by signals, not in a database column.** Signals are recorded
  in the event history, so a pause survives a worker crash and replays identically. A column the
  workflow polled would be a non-deterministic read. The `runs.status` column mirrors the state for
  the UI, but execution follows the signal.
- **Tool schemas are fetched once and frozen for the life of the run.** Because the fetch is an
  activity, replay returns the recorded schemas rather than re-asking the MCP servers. A run resumed
  next week sees the tools it started with, even if a server has been upgraded since. Workflow
  versioning, for free.

### The timeline is a projection, not a query against Temporal

`record_event` is an activity that upserts `(run_id, seq)` rows into Postgres. The unique constraint
plus the workflow-assigned `seq` is what makes replay safe: a repeated write is `DO NOTHING`, because
a repeat is never new information — the values are byte-identical to the row already there.

The UI polls for `seq > <highest seen>`. Since `seq` is dense and gapless, that single query is both
"what is new" and the guarantee that nothing is missed: a browser tab that sleeps through fifty
events resumes exactly where it left off. Temporal is never in the read path, so the timeline stays
readable long after the workflow has completed and its history has been archived.

### At-least-once, and the window that stays open

Temporal guarantees activities run *at least* once. A lost acknowledgement or a worker that dies
mid-flight means one logical tool call can execute twice. Tool calls are therefore keyed:

```
{run_id}:{step_position}:{turn}:{model_tool_call_id}
```

Every component is derived from workflow state, so both attempts compute the same key on every
replay. The second attempt finds the first's recorded result and returns it instead of calling the
tool again.

**This narrows the window; it does not close it.** The tool runs *before* the result row is written,
so a crash in between still repeats the side effect. Closing it entirely would require the tool
execution and the record to share a transaction, which no external MCP server can offer. The
durability suite asserts this honestly — `test_a_tool_interrupted_mid_call_runs_again_which_is_at_least_once`
exists to pin the real behaviour rather than the behaviour we would prefer.

### Unbounded history, and continue-as-new

Every model call, tool call and timeline event costs Temporal history events, and an agent loop has
no natural bound. A history that grows forever eventually hits the server's hard cap and the run
dies. So when Temporal suggests it, the workflow finishes the current execution and starts a fresh
one with an empty history under the same workflow id — the API's handle, its signals and its queries
keep working straight across the boundary.

The hand-over happens **between steps** because that is the only place the state is small: the
carry-over summary, the finished step outcomes, the frozen schemas. Mid-step it would be the entire
transcript, which is precisely the unbounded thing being escaped. The `seq` counter and the pause
flag are carried too, so the timeline stays one continuous sequence and a run paused before the
boundary is still paused after it.

### Two context bounds, neither of them a model call

- **Between steps:** `carry_over_for_next_step` takes the last assistant message, capped at 4000
  characters. Mechanical on purpose — deterministic, free, and safe to run inside workflow code.
- **Within a step:** `truncate_transcript` runs every turn and, if the transcript passes 200k
  characters, blanks out tool results oldest-first until it is back under — and no further. Tool
  results are what explode; a fetched page is tens of kilobytes, while every other message is bounded
  by a human or by the model's output limit. They are *replaced with a marker* rather than removed,
  because the model APIs require every assistant `tool_call` to be answered by a tool message
  carrying its id: deleting one orphans the call and the request is rejected. The message keeps its
  role and id, and only its content goes.

Both bounds are why the filesystem server matters: anything larger than a closing statement belongs
in a file, with the transcript carrying only the path. That is also the only channel by which bulk
work survives a continue-as-new.

### Two classes of failure, two mechanisms

A tool that *fails* — bad arguments, missing file — comes back as an error result, which goes into
the transcript for the model to read and correct. Raising would burn a Temporal retry and then kill
the step, when the useful behaviour is to let the agent try something else.

A tool that *cannot be reached* — dead subprocess, broken pipe — raises. The registry drops the
session so the next attempt respawns it, and Temporal retries the activity. Infrastructure failure is
not something a model can act on.

### MCP sessions are owned by the worker

Servers are stdio subprocesses spawned once at boot, not per run: a cold start costs hundreds of
milliseconds and is better paid at startup than mid-run. The npm-published ones are launched from
binaries installed ahead of time under `mcp-servers/`, never through `npx`, because stdout is the
JSON-RPC transport and npm writes its install summary there. Each server gets a supervisor task that
opens the connection and then parks, because `stdio_client` uses anyio cancel scopes, which must be
entered and exited in the *same* task.

Which servers exist is worker configuration, never harness data. A harness stores only server
*names*, so credentials and the sandbox root never reach the database or the browser. A harness
author can grant a step `filesystem` access; they cannot point it at `/etc`.

### One model adapter, many providers

The Gemini adapter targets its OpenAI-compatible endpoint rather than `google-genai`, so the same
code reaches DeepSeek, Qwen, Groq, a local Ollama or Mistral by changing `base_url` and the model
name. Rate limits are retried *inside* the activity by the SDK, because a 429 is transient and cheap
to wait out — letting it escape would spend one of the activity's three Temporal attempts on
something that needed a two-second pause.

Tools are exposed to the model as `server__tool`. Double underscore, because the OpenAI-compatible
APIs restrict tool names to `[a-zA-Z0-9_-]` while MCP server names may contain hyphens, which would
make a single separator ambiguous.

## Known limits

- **The idempotency window above is real.** A crash between a tool executing and its result being
  recorded repeats the side effect.
- **The sandbox is shared by every run on a worker.** Two concurrent runs both writing `report.md`
  will clobber each other. Per-run subdirectories would fix it; it is not built.
- **MCP sessions die with the worker.** A run resumed on another worker gets fresh sessions, which is
  safe only because these servers are stateless per call. A stateful server would need session
  affinity or re-establishment logic.
- **The 200k transcript bound is a mitigation, not a guarantee.** Only tool results are eligible for
  truncation, so a step that reaches the limit on assistant text alone passes through untouched.
  Truncation is also invisible: the count of dropped results is discarded rather than emitted as a
  timeline event, so a long step can quietly lose context with nothing in the UI to show it.
- **The timeline is polled, not streamed.** Simple and sufficient at this scale; a long run with a
  chatty agent will feel the poll interval.
- **`max_turns` is the only cost ceiling.** There is no token budget, no spend cap, and no timeout on
  a run as a whole.
- **No authentication.** Anyone who can reach the API can author a harness and run it against the
  worker's tools.
- **One task queue, one worker pool.** No routing of particular harnesses to particular workers, and
  no isolation between tenants.

## Requirements

Python 3.12 (via [uv](https://docs.astral.sh/uv/)), Node 20+ with [pnpm](https://pnpm.io),
PostgreSQL 18, and the [Temporal CLI](https://docs.temporal.io/cli).

## Running it

```
make install                     # backend and frontend dependencies
make test-db                     # create the test database
cp backend/.env.example backend/.env
```

Then one process per terminal:

```
make temporal                    # Temporal + Web UI on :8233
make worker                      # workflows and activities
make api                         # FastAPI on :8000
make frontend                    # Vite on :5173
```

Everything runs natively — no containers needed for development.

```
make check                       # lint and unit tests
make test-int                    # integration tests (needs Temporal and Postgres)
```
