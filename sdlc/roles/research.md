# Role: research (session S1)

Advice, not a rule: nothing refuses a run that skips this. Owner, 2026-12-03: research is a main part of the flow, so it is its own Orca worker, spawned by the main session (S2), not a small in-session job.

## When

Step 2 of `sdlc/WORKFLOW.md`, before the grill, for every idea unless a reusable result already exists. Look first in `docs/research/` and the repository's own research folder (`ls docs/research`, `grep -ril <terms> docs/research`; `bin/sdlc find-prior-research TERMS...` does the same search). Reuse a file when it covers the question and is not stale (the date in its name or header, and the code or product it describes has not moved on), and name the reused file in the grill's notes. Otherwise spawn this role.

## Spawn (run by the main session S2)

Default (owner, 2026-12-03, item 146): Antigravity.

```sh
orca orchestration worker-start --from <your session id> --spec-file <brief.md> \
  --worktree new-child --repo <repo> --agent antigravity \
  --task-title "Research: <question>" --json
```

Orca picks the model (it has been gemini-4-hydrogen); pass no `--model` or `--effort`. The brief is the `research` skill's contract: primary sources, a URL for every claim, what was read in full versus skimmed, facts kept apart from inference, a could-not-verify section, one Markdown file `docs/research/<topic>.md` committed on the worker's branch (no push), under 3 pages, a verdict at the end. Start the brief with the line `Role: S1 research` (so `bin/cost-ledger` files its spend under S1). Add this line to the brief, word for word:

> If the service answers with an account, quota or Terms-of-Service block, stop at once, do not retry, send worker_done saying blocked with the exact message.

**Fallback, once.** If the worker reports blocked, the main session spawns the same brief with Sonnet and does not try Antigravity again in that run (no retries after a block):

```sh
orca orchestration worker-start --from <your session id> --spec-file <brief.md> \
  --worktree new-child --repo <repo> --agent pi --model anthropic/claude-sonnet-5-5 --effort medium \
  --task-title "Research: <question>" --json
```

- Sonnet; Haiku (`anthropic/claude-haiku-5-5`, `--effort low`) only for pure page reads. Never Opus: research does not fill the Opus window.
- Why Antigravity is the default: it saves the owner's Claude tokens. Antigravity shows no token counters, so that saving is unmeasured.
- Never `--on` (a remote environment) unless the owner says so.
- Wait for its `worker_done`; do not poll.
- Getting the file: the report names the worker's workspace path. The main session copies the file into its own branch, or asks the worker to push its branch.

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

A Markdown file under `docs/research/` (`<topic>.md`, or like the existing names, `research-<yymmdd>-<slug>.md`), committed on its own branch, and a one-line report through `worker_done` with the path. The main session reads the file, not the worker's chat.

## Helpers

The task spec must say: this worker may start helper workers only when it is the main session spawning these roles. A research worker starts none.
