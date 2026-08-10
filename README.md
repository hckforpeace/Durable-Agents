# Durable Agents

[![CI](https://github.com/hckforpeace/Durable-Agents/actions/workflows/ci.yml/badge.svg)](https://github.com/hckforpeace/Durable-Agents/actions/workflows/ci.yml)

A durable agent runtime. You write a **harness** in the UI — a name and an ordered list of
plain-English steps, each with its own allowed tools. Each step runs as a bounded agent loop inside a
[Temporal](https://temporal.io) workflow, so a run survives crashes: kill the worker mid-flight,
start it again, and it resumes without redoing completed work.

Tools come from [MCP](https://modelcontextprotocol.io) servers over stdio, spawned as child
processes by the worker.

```
React ──HTTP──> FastAPI ──> Postgres        harnesses, runs, timeline
                   │
                   └──> Temporal ──> Worker ──> Gemini
                                       └─────> MCP servers (filesystem, fetch)
```

## Status

Early — the runtime is still being built. See [CLAUDE.md](./CLAUDE.md) for working rules.

## Requirements

Python 3.12 (via [uv](https://docs.astral.sh/uv/)), Node 20+ with [pnpm](https://pnpm.io),
PostgreSQL 18, and the
[Temporal CLI](https://docs.temporal.io/cli).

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

Everything runs natively — no containers needed for development. `make check` runs lint and tests.
