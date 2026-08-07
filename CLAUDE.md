# Durable Agents — working rules

Scope, architecture and the numbered build steps live in `PLAN.md` — a **local, untracked** file
(gitignored). Never commit it, and never copy its contents into tracked files.

## Git workflow (mandatory)

**Never commit a feature directly to `main`.** One branch per build step in PLAN.md.

### Branch names

`<type>/<kebab-case-scope>` — e.g. `feat/mcp-client`, `test/durability`, `chore/project-scaffold`.

Types: `feat`, `fix`, `chore`, `test`, `docs`, `refactor`.

### Commit messages

Conventional Commits: `<type>(<scope>): <imperative summary>`

- lower case, no trailing period, summary ≤ 72 chars
- imperative mood — "add worker entry point", not "added" or "adds"
- scope is the package touched: `domain`, `llm`, `mcp`, `temporal`, `db`, `api`, `frontend`
- body only when the *why* isn't obvious from the diff

```
feat(temporal): add call_model and call_tool activities
test(mcp): add integration tests against everything server
chore(backend): configure ruff, mypy, pytest
```

### Commit size

- Small. Each commit leaves the tree working — tests pass, nothing half-wired.
- A commit that only makes sense once the next one lands should have been one commit.
- Tests go in the same commit as the code they cover, never a trailing "add tests" commit.
- **Commit message body: 3 lines maximum, and usually none.** The summary line should carry it. Use
  a body only to explain a *why* the diff cannot show.

### Flow

1. Branch off `main` for the step.
2. Write the code for one commit's worth of work.
3. **Stop and wait for Pierre to review it. Never commit before he gives the go-ahead.**
4. Commit once approved, then repeat from 2.
5. Merge into `main` when the step's exit criterion in PLAN.md is met.
6. Delete the branch. Next step branches off the updated `main`.

One step in flight at a time. Never stack a new feature on an unmerged branch.

**Review gate:** every commit is reviewed before it exists. Write the changes, summarise what
changed and why, then stop. Do not run `git commit`, `git merge` or `git push` on your own
initiative.

## Code style

Optimise for someone reading the code once and understanding it. That is not the same as "clean
code", and where the two conflict, readability wins.

### Comments — minimal

- No comment that restates the code. `# increment counter` above `i += 1` is noise.
- No docstrings on obvious functions, no section-header banners, no type restatements.
- Comment only a **large or genuinely non-obvious block**: a subtle invariant, a workaround, a
  decision that looks wrong until explained. Say *why*, never *what*.
- Replay, determinism and idempotency logic is where comments actually earn their place.

### Functions — bigger, fewer

- **Do not decompose into many tiny single-purpose functions.** Chasing eight one-line helpers to
  understand one flow is harder to read than one honest 60-line function that runs top to bottom.
- Extract only when there is real reuse, or when a block is independently testable and genuinely
  self-contained.
- A long linear function that reads start to finish is good code here.
- No premature abstraction: no base classes, factories, registries or indirection layers until a
  second real implementation exists. Same rule as ports in PLAN.md.

### Exception: Temporal

The "few, larger functions" rule does **not** apply to workflow decomposition. Splitting into child
workflows is fine and encouraged wherever it helps — this is a durability boundary, not a code-tidiness
one. A child workflow gets its own event history, its own retry and timeout policy, its own
versioning, and its own bounded context. Those are real properties you cannot get by extracting a
function.

So: one long linear function inside a workflow, but as many child workflows as the execution model
genuinely calls for (per-step workflows, sub-agent delegation, anything needing independent
failure or history isolation).

### General

- Short and simple beats clever and general.
- Prefer explicit over configurable. Add options when something needs them, not before.
- Type hints on public boundaries; not on every local.

## Development environment

Fully native, no containers until step 17. Postgres installed on the host with a dedicated
`durable_agents_dev` database; Temporal via `temporal server start-dev`; worker, API and frontend
run directly with hot reload. Details in PLAN.md.
