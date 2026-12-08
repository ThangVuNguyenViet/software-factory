# Antigravity (agy) research spend on Spend lines (#668), and a cheaper merge-conflict fix (#738)

One design session, two tickets. **#668**: every agy research conversation gets a Spend line on its task, with its tokens and its
**list price**, marked as subscription. The weekly table counts it, the $60 spend cap does not, and the dispatcher on the Mac writes it
from a status line feed. It is built only when `dispatch doctor` finds agy answering again. **#738, folded in**: the week's build spend
came mostly from #662's warm Opus session fixing merge conflicts at a 250k-token context. A real conflict on an approved PR is fixed
by a fresh Sonnet worker briefed from the PR instead. Decided by the owner on the grill page, 7 Dec 2026, accepting every recommendation
(Q1 A, Q2 B, Q3 A, Q4 A, Q5 A). ADR: `docs/adr/0038-agy-list-price-outside-the-cap-and-conflict-fix-on-sonnet.md`.
Research: `docs/research/agy-usage-261206.md`.

## Terms

- **Spend line**: one line per session on a task's state comment: session, machine, harness and model, tokens, and dollars so far.
  The $60 spend cap and the weekly per-repo table add them up. _Avoid_: cost row, usage line.
- **agy research session**: an Antigravity CLI conversation started as an Orca research worker on the Mac (gemini-4-hydrogen-high).
  Its transcript is `~/.gemini/antigravity[-cli]/brain/<conversation>/`. _Avoid_: Gemini worker, scout.
- **List price**: what the same tokens would cost on Google's pay-per-token API, from Pi's Gemini table (gemini-4-hydrogen: $1.50 in,
  $7.50 out, $0.075 cached, per million tokens). Not a bill: agy runs on a quota subscription. _Avoid_: real cost, bill.
- **Conflict fixer**: the fresh Sonnet worker that merges main into an approved PR when GitHub's branch update could not.
  _Avoid_: rebase bot, resolver.

## Why

#662 put Pi and Claude Code sessions on each task's Spend lines; agy research sessions, which run only on the Mac, write none, so a
task that used agy research looks cheaper than it was (#669's Not done). Then the week to 6 Dec showed the build step in software-factory
taking $10.49 of $22.90 (#738), with no line saying why.

## Locked decisions

### Q1. Build the agy line now, or wait while agy is down? **A: approve now, build when agy answers again**

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| **A. Approve now, build when `dispatch doctor` finds agy answering** | good | good | good | good |
| B. Build now against old conversations on the Mac | good | mixed | mixed | mixed |
| C. Close #668: research stays on the Sonnet researcher | good | good | mixed | good |

Both Antigravity accounts were banned on 6 Dec; while agy is down no agy session runs, so there is nothing to count, and the Sonnet
researcher is already priced by #662. B would ship an untested reader of a format agy may change before it returns. C gives up on agy for good.
Cost of A: the first agy runs after the comeback go uncounted until the build lands.

### Q2. What money the agy line shows, and the cap. **B: list price, marked subscription; weekly table yes, cap no**

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| A. List price, counted by the cap and weekly table | good | mixed | mixed | good |
| **B. List price, marked subscription; weekly table counts it, the cap leaves it out** | good | good | good | good |
| C. Tokens only | mixed | good | good | good |

The list price lets agy and the Sonnet researcher compare per task; the cap stays about money actually spent. A would let the cap stop
work over money the subscription already covers. C hides the comparison. Weakest axis of B: two kinds of dollars on one comment, so the
subscription mark must be on the line.

### Q3. Who writes the agy line. **A: the dispatcher, on the Mac, when the agy worker reports done**

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| **A. The dispatcher on the Mac** | good | good | good | good |
| B. The design session that started it | good | mixed | mixed | good |

The dispatcher runs on the same machine as the transcript and already records every worker on the issue (`dispatch:workers`), so no
session needs ssh to the Mac. B fails when the design session is on brother-vm.

### Q4. Where the numbers come from. **A: a status line script on the Mac saves the latest figures per conversation**

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| **A. Status line script writes a per-conversation file** | good | good | mixed | good |
| B. Read the transcript (if it holds per-step usage) | good | mixed | poor | good |
| C. Start agy workers headless with `--output-format json` | poor | good | mixed | good |

The status line (https://antigravity.google/docs/cli/statusline/) is the one documented feed carrying the model id, the conversation id,
the tokens and agy's own list-price estimate including subagents, and it works for the interactive sessions Orca starts. The implementor
first looks at a real `transcript.jsonl` on the Mac and switches to B only if it carries the same numbers with nothing installed. C would
make research workers non-interactive. Risk of A: one more file installed on the Mac; a status line that never ran leaves the line out,
never a $0.

### Q5 (#738). Which fix for the build spend. **A: a fresh Sonnet worker fixes a real conflict on an approved PR; no critic again**

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| **A. Fresh Sonnet conflict fixer; a conflict-only head is not re-criticked** | good | good | mixed | good |
| B. Same build session, only skip the critic | good | good | good | mixed |
| C. Resume a warm session only when idle under 5 minutes | good | mixed | mixed | good |

The numbers (session logs, 6 Dec): #662's build ran as one Opus session that got 9 dispatches; its context grew from 45k to 280k tokens;
$16.30 in total, $7.39 when the owner approved the merge and **$8.91 after it** (two merge conflicts, three critic rounds on new heads);
$5.60 of the total was rewriting the whole context after idle gaps of 8 h, 4 h and 6 min (the 5-minute cache had expired, so the warm
session saved nothing). Since then, on main: a conflict fix gets no critic (sf#736, 7 Dec) and GitHub's branch update is tried first
(ADR 0035). What remains is the fixer: a real overlap still resumes the warm Opus implementor. **Target: spend after the merge approval
per task under $1 (was $8.91 on #662).** C was rejected because it fights the owner's rule "Do not compact or restart a session just for size".
Risk of A: a fresh worker can resolve a conflict worse than the code's author, so it runs the full test suite before pushing.

## Routine choices

- The agy line keeps the Spend line format, with harness `agy` and a `subscription` mark the cap's parser skips, for example:
  `Spend: session <conversation> on mac (agy gemini-4-hydrogen, subscription): 812,400 tokens, $1.73 list price so far.`
- Priced with Pi's Gemini table (`pi-ai` `providers/data/google.json`) by model id; when the status line carries agy's own
  `cost.total_usd`, the two are compared in the test, and Pi's table wins (one price source for every line).
- One line per agy conversation the task's workers started (Orca's worker record names the conversation); a conversation with no
  status-line file writes no line.

## Verified facts

- agy's `--output-format json` ends with `usage{input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens}`, with no model
  and no cost (https://antigravity.google/docs/cli/headless/).
- agy's status line script gets JSON on each update with `model.id`, `conversation_id`, token counts and `cost{total_usd, subagent_usd,
  estimated}` at list price (https://antigravity.google/docs/cli/statusline/).
- The transcript path is `brain/<conversation>/.system_generated/logs/transcript.jsonl`, with no documented schema. The docs say
  `~/.gemini/antigravity/brain`; the issue says `~/.gemini/antigravity-cli/brain`; check both.
- Antigravity plans are quotas (5-hour and weekly), not per-token bills; overage only through bought AI credits
  (https://antigravity.google/docs/plans/).
- Pi's table: gemini-4-hydrogen $1.50 / $7.50 / $0.075 per million (in, out, cache read), matching Google's page.
- `dispatcher/steps.py` `_verify` already skips the critic for `conflict-fix`; `workers.py` `CONFLICT_MSG` is the conflict brief;
  the build step resumes `task.implementor` (`ResumeWorker`) when one exists.

## Interfaces and seams

Ticket 1, #668 (waits for agy):

```python
# hooks/agy-statusline (installed on the Mac by bin/sf-install as ~/.gemini/antigravity-cli/statusline.sh)
# reads the status line JSON on stdin, writes ~/.orca/bots/god/state/agy-usage/<conversation_id>.json
#   {"conversation": str, "model": str, "input": int, "output": int, "cache_read": int, "agy_usd": float, "at": iso}
# and prints the status line text agy shows (unchanged look).

# dispatcher/metrics.py
def agy_spend_line(conversation: str, machine: str, usage_dir: Path) -> str:
    """The agy line from the saved status-line figures, priced with Pi's Gemini table; '' when no file."""

def parse_spend(text) -> list            # unchanged shape; harness 'agy ..., subscription'
def spend_since_reset(comments) -> float # skips lines whose harness says 'subscription' (Q2 B)
# dispatcher/weekly.py repo_table: counts agy lines in tokens and dollars like any other
# the dispatcher, on an antigravity worker's worker_done: posts agy_spend_line on the task's state comment
```

Ticket 2, #738 (builds now):

```python
# dispatcher.yaml
worker.roles.conflict: { model: anthropic/claude-sonnet-5-5, effort: medium }

# dispatcher/steps.py, the build step
if conflict_message(task) and 'merge' in task.approvals:
    return StartWorker('conflict', step.name)   # fresh, briefed with CONFLICT_MSG + the PR, never the warm implementor
# worker-done --role conflict  -> artifacts['conflict-fix'] set, the task moves on to verify -> merge-gate as today
```

## Test plan

- Ticket 1: `tests/test_dispatch_spend.py`: an agy usage file becomes the line above, priced by hand (oracle: tokens x Pi's hydrogen
  row); `spend_since_reset` leaves a subscription line out while `repo_table` counts it; no file means no line. The status line hook is
  run with the documented sample JSON. **Verification run**: one real agy research conversation on the Mac after agy is back; its line
  appears on the task and is within 10% of agy's own `cost.total_usd`. No formal model: no new states.
- Ticket 2: `tests/test_dispatch_merge.py`: an approved PR whose branch update failed with a conflict starts a `conflict` worker (role
  model Sonnet) and does not resume the implementor; a conflict before the owner's Merge still goes to the implementor; worker-done
  `--role conflict` sets `conflict-fix` and `_verify` moves on with no critic. **Verification**: the weekly page's after-merge-approval
  spend on the next conflict (target under $1). No statechart: one branch in one step, the existing tests cover the moves around it.

## Size

Small, two tickets: ticket 1 is about 150 lines (a hook, one metrics function, the cap filter, the post on worker_done); ticket 2 is about
40 lines. #668 itself carries ticket 1 and stays waiting until agy answers; ticket 2 is a new child issue filed now.

## Out of scope

- Restarting long sessions for size, or a 1-hour cache (C in Q5; the owner's no-restart rule stands).
- Claude models picked inside agy (their price is not on Google's page).
- Pricing agy's AI-credit overage (the owner has not turned it on).

## Risks

- agy may change its status line JSON before it comes back; the hook keeps unknown keys and the test pins the documented sample.
- A fresh conflict fixer could resolve a conflict badly: it runs the full test suite before pushing, and the owner's Merge stands only on
  a green run.

## Deferred

- None.

## Open threads

- Why the page server and its waiter on brother-vm were stopped twice during this grill (SIGTERM after ~20 h and ~20 min); likely the
  process sweep of ADR 0035 (processes contained per worker). Not part of either ticket.
