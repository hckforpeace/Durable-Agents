---
name: ticket
description: Create a Durable Agents ticket — a conversation with the user to define the scope and the technical implementation, written up against the ticket template (goal, current state, requirements, dependencies, notes) with a priority and label, then opened as a GitHub issue and placed on the "Durable Agents" project board in the chosen kanban column. Use when the user asks to create a ticket, file an issue, or add something to the board.
---

# Ticket

Talk the ticket through with Pierre until the scope and the technical implementation are settled,
then create a GitHub issue and put it on the **Durable Agents** project board.

## 1. Conversation

This is a **conversation, not a form**. The point is to leave with a scope and a technical approach
both of you actually agree on — the template is just where that conversation gets written down.

So: read the relevant code before asking, push back when the scope is vague or too large, propose a
technical implementation and let Pierre correct it, and keep going until the requirements are
concrete enough that someone could start work from them. Split the ticket in two if it turns out to
be two tickets. Do not fill the template with whatever the first answer was and call it done.

Use `AskUserQuestion` for the discrete choices below, batching related ones (max 4 per call), and
plain back-and-forth for everything that needs discussion.

**Scope.** Work through, in the user's words:

- **Goal** — what do we want to achieve?
- **Current state** — what is happening today / what is the problem?
- **Requirements** — the checklist items.
- **Dependencies** — other tickets, services, or work this is blocked by. May be empty.

`AskUserQuestion` options are only shortcuts; always let the free-text answer win. If you already
have enough context from the conversation to propose a draft answer, offer it as the first option
labelled `(Recommended)` rather than asking blind.

**Technical implementation.** Once the scope is settled, propose how you would build it — the files
and packages touched, the approach, anything that needs a decision — and iterate with Pierre until
it holds. The outcome goes in **Notes**; anything it turns into a must-do goes in **Requirements**.

**Metadata.** Last, and quickly:

- **Priority** — `P0`, `P1`, `P2`.
- **Label** — offer the repo's existing labels (`gh label list --repo hckforpeace/Durable-Agents`)
  plus an "Other" free-text path. Create the label with `gh label create` if it doesn't exist yet.
- **Column** — `Backlog`, `Ready`, `In progress`, `In review`, `Done`.
- **Title** — propose one derived from the goal; short, imperative, no trailing period.

Notes carry the technical discussion and any decisions made along the way. If nothing came out of
it, drop the section.

## 2. Body

Fill this template exactly. Keep the HTML comments out of the final body — they are prompts for the
interview, not content.

```markdown
# Goal

<goal>

# Current state

<current state>

# Requirements

- [ ] <requirement>

# Dependencies

- [ ] <dependency>

# Notes

<notes>
```

Empty **Dependencies** or **Notes** sections are omitted entirely rather than left blank.

## 3. Create

Write the body to a scratch file and pass it with `--body-file` — never inline a multi-line body in
the shell.

```bash
gh issue create \
  --repo hckforpeace/Durable-Agents \
  --title "<title>" \
  --body-file <scratch>/ticket.md \
  --label "<label>"
```

Then add it to the board and set Status and Priority. The IDs are stable — no need to look them up:

- project: `1` (owner `hckforpeace`), id `PVT_kwHOBHGClM4BhOYQ`
- Status field `PVTSSF_lAHOBHGClM4BhOYQzhgK5dk` — Backlog `f75ad846`, Ready `61e4505c`,
  In progress `47fc9ee4`, In review `df73e18b`, Done `98236657`
- Priority field `PVTSSF_lAHOBHGClM4BhOYQzhgK5uY` — P0 `79628723`, P1 `0a877460`, P2 `da944a9c`

```bash
item=$(gh project item-add 1 --owner hckforpeace --url <issue-url> --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["id"])')
gh project item-edit --id "$item" --project-id PVT_kwHOBHGClM4BhOYQ \
  --field-id PVTSSF_lAHOBHGClM4BhOYQzhgK5dk --single-select-option-id <status-option>
gh project item-edit --id "$item" --project-id PVT_kwHOBHGClM4BhOYQ \
  --field-id PVTSSF_lAHOBHGClM4BhOYQzhgK5uY --single-select-option-id <priority-option>
```

## Scopes

Project commands need the `project` scope. If gh reports a missing scope, stop and ask Pierre to run:

```
gh auth refresh -s project
```

Do not attempt to work around it.

## Finally

Print the issue URL and the column it landed in, then ask Pierre whether he wants you to start
working on the ticket now. If yes, follow the git workflow in `CLAUDE.md`: branch off `main` with a
name derived from the ticket's label and title, and begin. If no, stop there.
