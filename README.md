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
