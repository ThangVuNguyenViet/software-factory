# The critic child on a dispatcher task, grill defaults built unconfirmed, and the ideas folded in (sf#629, #640, #645, #689, #695)

On a dispatcher task, `critic-decide` names the one critic the implementor runs: the pi-subagents `reviewer` (Opus, pinned in `~/.pi/agent/settings.json`), with the exact call. It never says "child worker" again, and every brief and doc that describes the critic says the same thing in the same words. Grill questions the owner never answered are recorded when the task is approved, as "Built on default, unconfirmed". The issue, the PR description and the merge card show them, so a silent default can no longer reach a merge. A big PR counts as verified when its critic's review manifest for the head passes the review gate's check, whoever ran the critic (#695). The grill brief names `be-ambitious` as the design session's own per-task choice (#689). Two child tickets carry the rest: constraints shown as yes/no lines at Approve spec (#640), and one dispatcher failure filed once (#645).

The owner accepted all recommendations on the grill page: round 1 (q1-q3) on 6 Dec 2026 (send #1), rounds 3-4 (q5-q10) and Approve spec (q4) on 7 Dec 2026 (send #2). Session `~/.grill-with-ui/sessions/Users-vietthangvunguyen-Workspace-software-factory/20261206-113739`; its `today.html` is the Today graph. The visual `docs/critic-child-and-unconfirmed-defaults-visual.html` shows the critic and defaults flow of round 1.

Size: **medium**, three pieces of work:

| Ticket | What | Files | Verification |
| --- | --- | --- | --- |
| **sf#629** (this issue, one PR, with #695 and #689 folded in: owner, 5 Dec 2026, "one task, one PR") | Q1-Q3, Q9, Q10 | `bin/critic-decide`, `dispatcher/workers.py`, `dispatcher/steps.py`, `dispatcher/ui.py`, `bin/dispatch` (approve, worker-done), `dispatcher/cards.py`, `sdlc/WORKFLOW.md`, `sdlc/merge-checks.json` | Unit tests below. No user-level verification run: no screen changes. No formal model: verify's pass rule is one predicate (a passing manifest for the patch), not a new state. |
| **child: constraints (#640)** | Q5-Q7 | the design-session and implementor briefs (`dispatcher/workers.py`), `checks.grill_page_problem` (a Constraints section exists), the to-tickets and grill skills' ticket template | Unit tests on the brief text and the section check. No verification run, no model: brief text and one presence check. |
| **child: one failure, one issue (#645)** | Q8 | `dispatcher/fixes.py`, `bin/dispatch` (where tick failures are filed), `dispatcher/host.py` | Unit tests, including a replay of the eight 6 Dec brother-vm failures (#720-#731) that expects no issue filed inside 30 minutes. No formal model: a fold rule over a list of issues, tested by replay. |

The child tickets are filed with `bin/dispatch file-change --parent 629` and arrive approved. They touch different files from this PR, so neither is blocked by it.

## Terms

- **critic**: the one independent review of a big PR's head, run once, by a session that did not build it. Avoid: verifier, second review.
- **pi-subagents reviewer**: the `reviewer` child of the pi-subagents extension, run from inside the implementor's Pi session, with its model pinned to Opus in `~/.pi/agent/settings.json` (`dispatcher/install.py` `SUBAGENT_OVERRIDES`). Avoid: child worker, fresh subagent.
- **unconfirmed default**: a grill question the owner never answered, built on its recommendation. Avoid: assumption, skipped question.

- **constraint line**: one line of a spec's Constraints section (a limit, filter, cap, expiry, redaction or staff-managed control), marked with the owner's words that decided it or `proposed`. Avoid: rule, guard, restriction.
- **failure signature**: what makes two dispatcher failures the same failure: the step that raised it and the error's kind. Avoid: message, fingerprint.
- **verified** (a big PR's patch): its critic's review manifest for that head passes `review-gate.mjs verify`. Avoid: verifier ran, critic done.

## Why

From the carehub#1155 retro (PR 1186): `critic-decide` told the implementor to "run the critic as your own child (a fresh subagent or child worker)" (`bin/critic-decide`, about line 354) and named no agent or model. The implementor started a default Claude worker. It stopped at the bypass-permissions consent screen, which needs a person, so no critic ran. A pi reviewer later found 6 Must-Fix. Separately, three #1155 grill questions (watermark, strong-key merge, embeddings down) were never answered. The build went ahead on recommendations A/A/A and the PR description said nothing about it.

Folded in and sent as rounds:
- **#640** (retro of carehub#1180, PR #1184): the issue body carried constraints from the design session (a redactor-based personal-data rule, a size cap, a 90-day expiry, staff edit and delete of memory lines). The owner reversed all four only on seeing the built screen ("no redaction, no limits, why is this hint still here, is staff managing agent memory a thing?"), so the PR had several send-backs.
- **#645** (retro of sf#622): one cause filed a new fix issue each time (#622, #633, #639, #643 for one failed approved merge), and each ran a design session. On 6 Dec 19:53-20:06 one unreachable-VM error filed eight issues, #720 to #731, all with the identical signature, because each was closed within two minutes and a closed issue no longer holds its signature.
- **#695** (retro of carehub#1213, PR #1218): both critics ran as Opus Orca workers, the path critic-decide itself starts, and verify still read "not verified", so the implementor redid the role by hand.
- **#689** (owner in GOD chat, 7 Dec: "is every grill session come with an optional /skill:be-ambitious?" then "okay do that"): check, then make it an explicit choice.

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

### Q5 (#640): How a constraint in a spec reaches the owner before the build

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. A Constraints section, each line decided-by or proposed; proposed lines are yes/no lines at Approve spec** | good | good | mixed | good |
| B. Code greps the spec for cap, limit, redact, expire, retention, staff can | mixed | poor | mixed | good |
| C. No new step: constraints join the unconfirmed defaults, caught at the merge card | poor | mixed | poor | good |

**Decision: A** (owner accepted, 7 Dec 2026). The design session writes a `## Constraints` section in the design doc and in every ticket body: one line per constraint, each marked with the owner's words that decided it, or `proposed`. The Approve spec round shows each proposed line as its own yes/no question next to Approve spec; a "no" is removed before the issue is filed. Code checks only that the section is there (`None` is fine). Why: judging what counts as a constraint is the model's job (owner, 6 Dec: judgement to the model, code only for hard facts), and the yes/no lines put each one in front of the owner at the gate he already answers. Weakest axis, risk: a session can miss one. B lost because a grep catches words, not constraints; pick B if sessions keep leaving constraints out. C lost because #1184 shows constraints are expensive to undo after the build (screens and copy change).

### Q6 (#640): What the implementor does with a constraint the issue does not mark as the owner's

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. One batched dispatch ask before building any such constraint; the rest of the build goes on** | good | good | good | mixed |
| B. Build it and list it under Built on default, unconfirmed | mixed | mixed | poor | good |

**Decision: A** (owner accepted, 7 Dec 2026). Every constraint the implementor would add, or that the issue marks `proposed` and the owner never answered, goes on one `bin/dispatch ask` page as yes/no lines, once per task. The rest of the build goes on while it waits. Why: building and reverting a constraint is the expensive path #1184 took. Weakest axis, cost: one more page per task with unreviewed constraints, which Q5 makes rare. B lost; pick it if asks pile up so much that waiting costs more than the occasional send-back.

### Q8 (#645): When a dispatcher failure is the same failure as one already filed

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Step + error kind as the signature; fold into an open or 24-hour-closed issue; an unreachable machine is an outage filed only after 30 minutes** | good | good | mixed | good |
| B. Step + exception class only | mixed | mixed | mixed | mixed |
| C. Keep the text signature, hold a closed signature 24 hours | mixed | poor | mixed | good |

**Decision: A** (owner accepted, 7 Dec 2026). A tick failure is signed by the step that raised it and the error's kind: the exception class, or the Orca error code (such as `remote_runtime_unavailable`), never its text. A repeat of an open signature, or of one closed in the last 24 hours, is added to that issue as a comment with its log tail (reopening it if closed), never filed anew. A machine the dispatcher cannot reach (Orca `remote_runtime_unavailable`, ssh refused or timed out) is an outage: it is retried quietly and filed once, as an outage and not a factory fix, only when it lasts over 30 minutes. The same signature rule applies to `start-refused`, which is also keyed on `_plain(text)` today; `setup` and `not-ready` are keyed by role and stay. Why: it removes both causes in the records, a fresh issue after a fast close and an outage read as a bug. Weakest axis, risk (could hide): two different bugs raising the same error kind in the same step land on one issue; each folded comment keeps its own log tail, so that issue's one session sees both. B lost because it leaves the fast-close repeats and the outage; pick it if fix issues are never closed before their fix is running. C lost because the #622 run differed by file names, which stripping numbers does not catch.

### Q9 (#695): What counts as verified for a big PR

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The critic's manifest for the head passes the review gate's check, whoever ran it** | good | good | good | good |
| B. Keep `worker-done --role verifier` as the only signal and fix the brief | mixed | mixed | mixed | good |

**Decision: A** (owner accepted, 7 Dec 2026). `worker-done --role verifier --manifest <review-manifest.json>` runs `review-gate.mjs verify` on the manifest and refuses without one, or when it fails, or when it reads another head than the PR's patch (or the fix-of chain critic-decide recorded). The tick also accepts a passing manifest that a queued critic (`critic-decide --start`, or off a dispatcher task) wrote for the head, and records `verified-patch` from it. Why: it checks what the work produced, not how it ran. Q1 kept the Orca worker as an official fallback, so a critic that is not a pi-subagents child must count. Best on every axis; every critic must leave a manifest, which the review gate's spec already makes it write. B lost; pick it if critics stop writing manifests.

## Routine choices

- **Q2, how far the wording fix reaches: A** (owner accepted the recommendation, 6 Dec 2026). The critic instruction is one shared sentence in `dispatcher/workers.py`, used by `critic-decide`'s print and the verify brief (`CRITIC_CHILD`). The same text, adapted, goes into the `dispatcher/steps.py` verify docstring (about line 311), `sdlc/WORKFLOW.md` (step 7 bullets at lines 19-20 and the S3 line at 36) and step 5 of the managed sdlc block in `sdlc/merge-checks.json`. That text: on a dispatcher task the implementor runs the pi-subagents reviewer; otherwise `critic-decide` queues a pi Opus worker. Then `bin/sdlc sync write` updates every repository's AGENTS.md. No new lint. If the wording drifts again, that repeat is the trigger for a test (owner's 6 Dec rule: code only when a mistake repeats).

## Routine choices (rounds 2-4)

- **Q4, Approve spec: A** (owner accepted, 7 Dec 2026, in the same send as rounds 3-4). This doc was rewritten from exactly those answers; nothing here goes beyond them.
- **Q7 (#640 wider search), keep all three** (owner accepted, 7 Dec 2026): carehub #1154's about $1 of model cost per shop for the scout (decision 41), #1159's server-side redaction of imported chats and the handbook before the seller MCP shows them (decisions 75 B, 81; merged 7 Dec), and #1162's cost cap per card for the change builder (decision 130). Nothing goes to those lanes. ADR-0006's "writes off at limit 0" is the owner's own rule and was left out of the search.
- **Q10 (#689), be-ambitious is optional, chosen per task by the design session** (owner accepted, 7 Dec 2026). The grill brief names it with when it pays (a new product or feature, a foggy idea, an idea whose real goal is beyond what was typed), default off for fixes and retros, and round 1's `note` says whether it ran and why. The answer #689 asked for:

  | Where | How it is used today |
  | --- | --- |
  | `sdlc/WORKFLOW.md` step 1 | "on the raw idea, before research: optional, the agent may choose" |
  | `dispatcher/workers.py` grill brief | not named for the grill; only in `SKILL_NAMES` and the Fable animation brief |
  | grill sessions since 1 Dec | 0 of 44 ran it; sf#648 discussed it as its topic; GOD ran it by hand once (CareHub onboarding scout, 5 Dec) |
  | spec quality with or without it | no record compares them |

  | Option | Cost on Opus | |
  | --- | --- | --- |
  | **Optional per task, the session chooses (chosen)** | about 5k tokens only when used | |
  | Always on | about 5k tokens per grill, about 220k a week at this week's 44 | |
  | Big or foggy work only, by code | about 5k per flagged grill; code cannot judge "foggy" | |

## Verified facts

- `dispatcher/workers.py` `CRITIC_CHILD` (the verify brief) and `IMPLEMENTOR_BRIEF` already name the pi-subagents reviewer, never an Orca worker (ADR 0024, commit 8c3f192).
- `dispatcher/install.py` `SUBAGENT_OVERRIDES` pins `reviewer` to `anthropic/claude-opus-5-5`; this Mac's `~/.pi/agent/settings.json` has it.
- `bin/critic-decide` `dispatcher_task()` detects a dispatcher task (a closing issue with a `step:` label) and then records `critic.status = 'child'` without starting anything. Off a dispatcher task, `start_critic()` queues a pi Opus worker (`CRITIC_MODEL`) through `queue.mjs`.
- `bin/dispatch approve` already reads the grill session for `checks.grill_page_problem` and `note_session`. It only reads it on the same machine (`Path(session).is_dir()`); `ui._read_state` reads it over ssh.
- The PR template is `.github/pull_request_template.md`, managed from `sdlc/merge-checks.json` by `bin/sdlc-sync`.

- `dispatcher/fixes.py` `_plain` already strips ids, hashes, numbers and paths; `existing()` reads only open `fix` issues; `closed_unloaded()` reuses a closed one only when its fix is not yet running. #720-#731 carry one identical signature (`tick-error:orca orchestration worker-show --dispatch # --json --environment brother-vm: err`).
- `bin/dispatch` worker-done records `verified-patch` only for `--role verifier` (about line 2017 on 6 Dec main); `steps._verify` and `trusted_merge` read only that artifact. No code checks which agent ran the critic; the reviewer is named only in brief and doc text.
- `~/.orca/bots/god/bin/review-gate.mjs verify --manifest <file>` is the manifest check.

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

```python
# sf#629 PR, #695: bin/dispatch worker-done
#   --manifest <review-manifest.json>   required with --role verifier on a big PR
#   runs review-gate.mjs verify; checks manifest head == the PR head (or a head in the recorded fix-of chain); else refuses
# dispatcher/steps.py _verify: a passing manifest for task.patch found by the tick (queued critic) -> verified-patch, Move

# sf#629 PR, #689: dispatcher/workers.py grill brief gains one line
BE_AMBITIOUS = ('`be-ambitious` is yours to choose per task, before research: use it for a new product or feature, a foggy idea, or an idea '
                'whose real goal is beyond what was typed; skip it for fixes and retros. Say in round 1\'s note whether it ran and why.\n')

# child #640: design-session brief, to-tickets template and implementor brief
#   design doc and every ticket body carry "## Constraints" (one line each: "<constraint> (owner, <date>: \"<words>\")" or "<constraint> (proposed)", or "None")
#   Approve spec round: one yes/no question per proposed line next to Approve spec
#   checks.grill_page_problem / approve: refuse when the design doc has no "## Constraints" section
#   IMPLEMENTOR_BRIEF: before building a constraint not marked with the owner's words, one batched bin/dispatch ask of yes/no lines; build the rest meanwhile

# child #645: dispatcher/fixes.py
def tick_error(step: str, err: BaseException | str) -> Failure: ...   # key = f'{step}/{kind}', kind = exception class or Orca error code
def outage(machine: str) -> Failure: ...                               # transient; filed once after 30 minutes
def existing(repo, failure, closed_within=timedelta(hours=24)) -> Optional[int]: ...   # open, or closed within 24 h (reopened)
# file(): a repeat comments the new log tail on that issue
```

## Test plan

- `tests/test_critic_decide.py`: on a dispatcher task, the BIG output names "pi-subagents reviewer", the head and the spec file, and contains neither "child worker" nor "fresh subagent". The spec file exists. `--start` on a dispatcher task queues the pi Opus worker (agent pi, model `anthropic/claude-opus-5-5`, effort medium), using the existing fake queue. Update the existing `assertIn('your own child', ...)` at line 190.
- `dispatcher` tests: `CRITIC_CHILD` and critic-decide's print share `CRITIC_HOW`, so a test asserts both render the same sentence.
- `unconfirmed_defaults`, on a fixture state.json with answered, open, deferred and reopened questions plus the Approve spec question, returns exactly the open, deferred and reopened questions with their recommended option text. An unreadable session returns `[]`.
- `bin/dispatch approve ... grill` against that fixture records `unconfirmed-defaults` = 3 and posts the block (through the fake gh); with all answered, no block.
- Merge card: the line appears when the artifact is > 0 and is absent otherwise.
- `tests/test_sdlc_sync.py`: the synced block and PR template carry the new step 5 wording and the new section.
- #695: `worker-done --role verifier` without `--manifest` is refused; with a manifest that fails `review-gate verify` is refused; with one for another head is refused; with a passing one for the head records `verified-patch`. The tick records `verified-patch` from a passing manifest a queued critic wrote, and verify moves on.
- #689: the grill brief contains the be-ambitious line; build briefs do not.
- `python3 tests/run_all.py` green, with failures that also fail on main named.

Child tickets (tested in their own PRs):
- #640: the design-session brief and to-tickets template carry the Constraints section; approve refuses a design doc without it and accepts `None`; the implementor brief carries the one-batched-ask line.
- #645: two messages for one step that differ only in numbers, shas or file names give one signature; a repeat within 24 hours of a close comments on (and reopens) that issue; the eight #720-#731 failures replayed give no issue inside 30 minutes and one outage issue after it; `start-refused` keyed the same way.

## Out of scope

- A lint that fails on stale critic wording (Q2 B; only if the wording drifts again).
- Blocking approval on open questions (Q3 B).
- Changing who decides big or small, the critic's role text, or one-round verify.
- Re-running the critic for carehub PR 1186 (already merged with a pi reviewer's fixes).

- Re-grilling or changing carehub #1154, #1159, #1162 (Q7 kept all three).
- Measuring spec quality with and without be-ambitious (no data; revisit if sessions skip it on work that needed it).

## Risks

- A grill session on a machine that is down at approval gives `[]`, and the block is skipped silently. Mitigation: log a line in the approve output when the session cannot be read.
- Repositories that are not synced keep the old step 5 text until `sdlc sync write` runs. The PR runs it for every repo in `merge-checks.json`.

- #640: a session misses a constraint in its Constraints section (Q5's weakest axis); a repeat is the trigger for Q5 B's grep.
- #645: two bugs with the same step and error kind share one issue; each comment keeps its log tail.

## Deferred

None.

## Open threads

None.
