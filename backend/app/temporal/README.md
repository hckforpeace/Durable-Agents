# Temporal layer

This package is the durability boundary. `HarnessWorkflow` decides *what* happens; `Activities`
performs anything that touches the network, the filesystem or a clock. Everything below follows
from keeping those two apart.

## Why Temporal at all

An agent run is long, stateful and made of expensive steps. Halfway through a five-step harness the
process holds a transcript, a position in the loop, and the results of a dozen model and tool calls.
Lose the process and, without help, you lose all of it and start again — repaying for work already
done.

Temporal removes that failure mode. The workflow's progress lives on the server, not in the worker's
memory, so a killed worker resumes exactly where it stopped. That claim is not taken on trust here:
`tests/integration/test_durability.py` kills a worker mid-run and asserts the resumed run re-calls
nothing already completed.

## Determinism, and why it is the whole design

Temporal does not snapshot your variables. It recovers by **re-running the workflow function from
the first line**, feeding it the recorded results of everything it already did. That only works if
re-running takes the same path, which is why workflow code must be deterministic: no clock, no
randomness, no I/O, no reading anything that might have changed.

The split is therefore not a style choice:

| | workflow | activity |
|---|---|---|
| contains | decisions, control flow | effects |
| replayed | yes, every recovery | no — the result is read back from history |
| may do I/O | never | anything |

`call_model` is the clearest case. An LLM is about as non-deterministic as software gets, so it sits
behind an activity. The first run records what the model said; every replay reads that recording
instead of asking again. From the workflow's side the call has become deterministic — the
non-determinism was quarantined at the boundary.

## What happens on a crash

Every activity leaves a trail on the Temporal server: `ActivityTaskScheduled`, `ActivityTaskStarted`
and — if it finished — `ActivityTaskCompleted`. That last event carries the entire decision:

```
history contains ActivityTaskCompleted?
    yes  ->  replay returns the recorded result, the activity does not run
    no   ->  the work still looks undone, so it is scheduled again
```

No code in this repository asks whether to retry. The server owns the history, the timeouts and the
attempt counter; the worker only executes what it is handed. `RETRY` in `workflows.py` is a
*declaration* passed to the server, not logic that runs.

A dead worker is indistinguishable from a slow one, so the server notices by timeout: `Started` with
no `Completed` before `start_to_close_timeout` expires becomes `ActivityTaskTimedOut`, and the retry
policy decides what happens next.

## At-least-once, stated honestly

One case cannot be resolved cleanly: an activity that was in flight when the worker died. Its work
may have completed with the acknowledgement lost in the crash. Temporal's two options are to assume
success (and silently lose work when it did not) or to retry (and occasionally do the work twice).
It retries. That is the correct choice, and it is what **at-least-once** means.

So an activity here may run twice. Not often, only around a crash, but the code must survive it. The
answer is never to detect duplicates — it is to give every write a deterministic identity so a
duplicate cannot do damage. Run events carry a `seq` assigned by the *workflow* rather than by the
database: replay lands on the same number, the write is an upsert on `(run_id, seq)`, and the second
write updates the row already there instead of inserting a fabricated event. An auto-increment
column would have produced a timeline claiming work happened twice.

Note what Temporal is reasoning about: only its own ledger. It has no idea Postgres was touched.
Idempotency past the activity boundary is this codebase's responsibility, not the framework's.

## Two histories, deliberately

Temporal's database and ours record different things and neither replaces the other.

**Temporal's history** is execution truth — the ledger recovery runs on. It is shaped like Temporal,
not like the product, reachable only through Temporal's API, and it ages out on a retention policy.

**Our `run_events`** is what the product remembers: a timeline the UI can poll, joinable in SQL
against harnesses and runs, and outliving Temporal's retention.

Temporal owns how execution recovers. We own what the product remembers.

## Retries live at two layers, on purpose

The OpenAI SDK retries inside `GeminiModel` (`max_retries=4`), and Temporal retries the activity
(`maximum_attempts=3`). That is not redundancy — the layers handle different failure classes.

A 429 is a transient blip that clears in seconds; absorbing it in-process is far cheaper than
burning one of three activity attempts on a pause. Anything the SDK cannot ride out escapes to
Temporal, which treats it as a real failure with backoff between attempts. Blips near the call,
crashes at the orchestrator.

## Reading `workflows.py`

Three decisions in that file are worth knowing before changing it.

**Tool schemas are fetched once, through an activity.** On replay Temporal returns the recorded
result rather than re-asking the MCP servers, so a run resumed next week sees the schemas it started
with even if a server has been upgraded since. Schema stability across a run, at no cost.

**Tool calls within a turn run sequentially, not concurrently.** Calls in one turn can depend on each
other — write a file, then read it — and a fixed order keeps the replayed history stable.

**A failing tool returns an error result rather than raising.** Retrying a tool the model called with
bad arguments will fail identically three times and then kill the step; handing the error back to
the model lets it correct itself. Genuine infrastructure failures — a dead MCP session — still raise
from inside the registry and are retried normally.

## Sandbox imports

The `workflow.unsafe.imports_passed_through()` block exists because Temporal sandboxes workflow
modules to catch non-deterministic imports. `io.py` is kept free of heavy dependencies for the same
reason: the workflow needs the activity argument types without dragging the OpenAI or MCP clients
into the sandbox.
