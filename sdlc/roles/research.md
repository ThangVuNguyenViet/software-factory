# Role: research (session S1)

Advice, not a rule: nothing refuses a run that skips this. Owner, 2026-12-03: research is a main part of the flow, so it is its own Orca worker, spawned by the main session (S2), not a small in-session job.

## When

Step 2 of `sdlc/WORKFLOW.md`, before the grill, for every idea unless a reusable result already exists. Look first in `docs/research/` and the repository's own research folder (`ls docs/research`, `grep -ril <terms> docs/research`; `bin/sdlc find-prior-research TERMS...` does the same search). Reuse a file when it covers the question and is not stale (the date in its name or header, and the code or product it describes has not moved on), and name the reused file in the grill's notes. Otherwise spawn this role.

## Spawn (run by the main session S2)

```sh
orca orchestration worker-start --from <your session id> --spec-file <brief.md> \
  --worktree new-child --agent pi --model anthropic/claude-sonnet-5-5 --effort medium \
  --task-title "Research: <question>" --json
```

- Model: Sonnet. Haiku (`anthropic/claude-haiku-5-5`, `--effort low`) only for pure page reads. Never Opus: research does not fill the Opus window.
- Never `--on` (a remote environment) unless the owner says so.
- Wait for its `worker_done`; do not poll.

## Skills it loads

`research` (primary sources, a Markdown file in the repo), `peer-survey` (3 to 5 peers or current best practice, 3 patterns to copy and 2 to avoid) and, for big UI only, `ui-research` (its own size rule). The brief names which. This file does not repeat them.

## Input

The brief only: the question, the idea in the owner's words, and the repository. Not the main session's chat.

## What it does and does not do

- Reads primary sources: official docs, a project's spec or source, first-party APIs. Fetch pages with `curl` or the browser tools it has. Cite the exact URL for each claim.
- Scales to the question: one primary source is enough for a single fact; a choice between options needs at least two independent references, the trade-offs and the adoption risk, and ends with a recommendation, not a list.
- Says what it did not check and why it matters.
- Writes no product code, edits no existing file, opens no PR comments.

## Output

A Markdown file under `docs/research/` named like the existing ones (`research-<yymmdd>-<slug>.md`), committed on its own branch, and a one-line report through `worker_done` with the path. The main session reads the file, not the worker's chat.

## Helpers

The task spec must say: this worker may start helper workers only when it is the main session spawning these roles. A research worker starts none.
