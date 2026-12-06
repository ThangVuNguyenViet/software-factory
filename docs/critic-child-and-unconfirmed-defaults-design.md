# The critic child on a dispatcher task, and grill defaults built unconfirmed (sf#629)

On a dispatcher task, `critic-decide` names the one critic the implementor runs: the pi-subagents `reviewer` (Opus, pinned in `~/.pi/agent/settings.json`), with the exact call. It never says "child worker" again, and every brief and doc that describes the critic says the same thing in the same words. Grill questions the owner never answered are recorded when the task is approved, as "Built on default, unconfirmed". The issue, the PR description and the merge card show them, so a silent default can no longer reach a merge. The owner accepted all three recommendations on the grill page on 6 Dec 2026 (session `~/.grill-with-ui/sessions/Users-vietthangvunguyen-Workspace-software-factory/20261206-113739`, send #1). The grill also drew a Today graph of the current flow, `today.html`, in that session folder.

Size: **small**. About 6 files of Python plus doc text, one PR, one implementor. No ticket breakdown.

## Terms

- **critic**: the one independent review of a big PR's head, run once, by a session that did not build it. Avoid: verifier, second review.
- **pi-subagents reviewer**: the `reviewer` child of the pi-subagents extension, run from inside the implementor's Pi session, with its model pinned to Opus in `~/.pi/agent/settings.json` (`dispatcher/install.py` `SUBAGENT_OVERRIDES`). Avoid: child worker, fresh subagent.
- **unconfirmed default**: a grill question the owner never answered, built on its recommendation. Avoid: assumption, skipped question.

## Why

From the carehub#1155 retro (PR 1186): `critic-decide` told the implementor to "run the critic as your own child (a fresh subagent or child worker)" (`bin/critic-decide`, about line 354) and named no agent or model. The implementor started a default Claude worker. It stopped at the bypass-permissions consent screen, which needs a person, so no critic ran. A pi reviewer later found 6 Must-Fix. Separately, three #1155 grill questions (watermark, strong-key merge, embeddings down) were never answered. The build went ahead on recommendations A/A/A and the PR description said nothing about it.

## Locked decisions

### Q1: Which critic critic-decide names on a dispatcher task

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The pi-subagents reviewer, named exactly; `--start` as the fallback** | good | good | good | good |
| B. Print an Orca worker-start command (`--agent pi --model anthropic/claude-opus-5-5 --effort medium`) and fall back to pi-subagents on a consent prompt | mixed | mixed | mixed | poor |
| C. critic-decide starts the critic itself on dispatcher tasks too | good | mixed | good | mixed |

**Decision: A** (owner accepted the recommendation, 6 Dec 2026). `critic-decide` prints the one call to make: the pi-subagents `reviewer` on the PR head, given the review-gate spec file it writes. It also says, in words, never an Orca worker and never a Claude Code child. An implementor without the pi-subagents tool reruns `critic-decide --start`, which queues the pi Opus worker that `critic-decide` already starts off a dispatcher task (`start_critic`).

Why: it keeps ADR 0024 (one implementor per ticket, with the critic as its own pi-subagents child and no extra worktree) and removes the ambiguity that caused #1155. The consent-screen fallback the issue asked for is not needed: the consent screen is Claude Code's, and a pi-subagents child never shows it. B lost because it contradicts ADR 0024 (an Orca worker per critic, an extra worktree and session). Pick B only if the pi-subagents reviewer cannot read the PR head from the implementor's checkout, or if every critic must be visible as its own Orca worker. C lost because the model has to be taken out of starting the critic only if implementors keep misrunning it after the exact call is printed; that is the trigger to revisit.

### Q3: Grill questions not answered at approval

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Record, don't block** | good | good | mixed | good |
| B. Block approve while any question is open | poor | good | good | good |
| C. Wording only in the implementor brief | mixed | mixed | poor | good |

**Decision: A** (owner accepted the recommendation, 6 Dec 2026). `bin/dispatch approve <task> grill` reads the task's grill session (artifact `grill-session`, over ssh when it lives on another machine, as `ui.session_facts` already does). Every question that is open, reopened or deferred, except the final Approve spec question, is recorded with its recommendation as an unconfirmed default. Three places show the list:
1. The issue: a "Built on default, unconfirmed" block in a state comment that code writes at approval.
2. The PR description: a `## Built on default, unconfirmed` section in the managed PR template, which the implementor fills from that block (the implementor brief says so). With none, it says "None".
3. The merge card: one line, "N unconfirmed defaults", linking the issue comment. It is shown only when N > 0.

Why: it keeps the owner's bulk approvals ("start them all") moving and turns a silent default into a fact he sees on the issue and on the PR he merges. Code reads the session; no model has to remember to. Weakest axis, risk: a wrong default can still be built, and it is caught at the merge card, not before the build. B lost because it would hold up bulk approvals; pick B if every decision must be explicit before any line is built. C lost because it relies on the model finding a session that may be on another machine.

## Routine choices

- **Q2, how far the wording fix reaches: A** (owner accepted the recommendation, 6 Dec 2026). The critic instruction is one shared sentence in `dispatcher/workers.py`, used by `critic-decide`'s print and the verify brief (`CRITIC_CHILD`). The same text, adapted, goes into the `dispatcher/steps.py` verify docstring (about line 311), `sdlc/WORKFLOW.md` (step 7 bullets at lines 19-20 and the S3 line at 36) and step 5 of the managed sdlc block in `sdlc/merge-checks.json`. That text: on a dispatcher task the implementor runs the pi-subagents reviewer; otherwise `critic-decide` queues a pi Opus worker. Then `bin/sdlc sync write` updates every repository's AGENTS.md. No new lint. If the wording drifts again, that repeat is the trigger for a test (owner's 6 Dec rule: code only when a mistake repeats).

## Verified facts

- `dispatcher/workers.py` `CRITIC_CHILD` (the verify brief) and `IMPLEMENTOR_BRIEF` already name the pi-subagents reviewer, never an Orca worker (ADR 0024, commit 8c3f192).
- `dispatcher/install.py` `SUBAGENT_OVERRIDES` pins `reviewer` to `anthropic/claude-opus-5-5`; this Mac's `~/.pi/agent/settings.json` has it.
- `bin/critic-decide` `dispatcher_task()` detects a dispatcher task (a closing issue with a `step:` label) and then records `critic.status = 'child'` without starting anything. Off a dispatcher task, `start_critic()` queues a pi Opus worker (`CRITIC_MODEL`) through `queue.mjs`.
- `bin/dispatch approve` already reads the grill session for `checks.grill_page_problem` and `note_session`. It only reads it on the same machine (`Path(session).is_dir()`); `ui._read_state` reads it over ssh.
- The PR template is `.github/pull_request_template.md`, managed from `sdlc/merge-checks.json` by `bin/sdlc-sync`.

## Interfaces and seams

```python
# dispatcher/workers.py
CRITIC_HOW = ('Run the critic as the pi-subagents reviewer from this Pi session (its model is pinned to Opus in '
              '~/.pi/agent/settings.json) on the frozen head {head} of {repo}#{pr}, with the review-gate spec {spec}. '
              'Never an Orca worker, never a Claude Code child. No pi-subagents tool here? Rerun critic-decide with --start.')
# used by CRITIC_CHILD.format(...) and imported by bin/critic-decide for its BIG line on a dispatcher task
```

```python
# bin/critic-decide
p.add_argument('--start', action='store_true',
               help='on a dispatcher task, queue the pi Opus critic worker instead of running it as your pi-subagents child')
# BIG on a dispatcher task: still writes the review-gate spec file (so the child has it), prints CRITIC_HOW filled in
```

```python
# dispatcher/ui.py (next to session_facts)
def unconfirmed_defaults(session: str, machine: Optional[str] = None) -> List[dict]:
    """[{'id': 'q2', 'title': ..., 'rec': 'A: <option text>'}] for every open, reopened or deferred question
    except the final Approve spec one; [] when the session cannot be read."""

# dispatcher/ledger.py or bin/dispatch approve
#   after record_approval(task, 'grill', ...): defaults = ui.unconfirmed_defaults(session, task.machine)
#   record_artifacts(task, {'unconfirmed-defaults': str(len(defaults))}) and post a state-style comment
#   "Built on default, unconfirmed" listing each (title -> recommendation), or nothing when the list is empty.

# dispatcher/cards.py: the merge card adds "N unconfirmed defaults (<issue comment link>)" when the artifact is > 0
# sdlc/merge-checks.json PR template: a "## Built on default, unconfirmed" section ("None" when empty)
# dispatcher/workers.py IMPLEMENTOR_BRIEF: copy that issue block into the PR section
```

## Test plan

- `tests/test_critic_decide.py`: on a dispatcher task, the BIG output names "pi-subagents reviewer", the head and the spec file, and contains neither "child worker" nor "fresh subagent". The spec file exists. `--start` on a dispatcher task queues the pi Opus worker (agent pi, model `anthropic/claude-opus-5-5`, effort medium), using the existing fake queue. Update the existing `assertIn('your own child', ...)` at line 190.
- `dispatcher` tests: `CRITIC_CHILD` and critic-decide's print share `CRITIC_HOW`, so a test asserts both render the same sentence.
- `unconfirmed_defaults`, on a fixture state.json with answered, open, deferred and reopened questions plus the Approve spec question, returns exactly the open, deferred and reopened questions with their recommended option text. An unreadable session returns `[]`.
- `bin/dispatch approve ... grill` against that fixture records `unconfirmed-defaults` = 3 and posts the block (through the fake gh); with all answered, no block.
- Merge card: the line appears when the artifact is > 0 and is absent otherwise.
- `tests/test_sdlc_sync.py`: the synced block and PR template carry the new step 5 wording and the new section.
- `python3 tests/run_all.py` green, with failures that also fail on main named.

## Out of scope

- A lint that fails on stale critic wording (Q2 B; only if the wording drifts again).
- Blocking approval on open questions (Q3 B).
- Changing who decides big or small, the critic's role text, or one-round verify.
- Re-running the critic for carehub PR 1186 (already merged with a pi reviewer's fixes).

## Risks

- A grill session on a machine that is down at approval gives `[]`, and the block is skipped silently. Mitigation: log a line in the approve output when the session cannot be read.
- Repositories that are not synced keep the old step 5 text until `sdlc sync write` runs. The PR runs it for every repo in `merge-checks.json`.

## Deferred

None.

## Open threads

None.
