# sf#755: catch what the #717 critic caught, before the critic

On #717 (PR #732) the critic found four Must-Fix that the implementor's own checks missed, and the critic itself ran as an improvised `pi -p` because the pi-subagents reviewer tool was not in the worker's session. This change fixes the missing tool, makes the two findings that are facts into code (one locked writer per page session; a red twin for every model rule), and gives the two judgement calls to the implementor's brief and the critic's rubric. It is one PR (owner, Q6). Decisions: ADR 0034. Visual: the proposed check flow in the grill session (`visual.html`); Today: how a PR is checked now.

## Terms

- **Red twin**: a copy of a checked state model with the guarded bug put back (a constant such as `FIXED = FALSE`, or the before-model), under which TLC must report that one named rule broken. It proves the rule can fail. _Avoid_: mutant model, negative test.
- **Page session**: the folder behind one owner page (a review page or a one-question page): its `state.json`, events and thread, written by the page server's hook and by the tick, only through its one locked writer. _Avoid_: grill session (for a review page), page state.
- **Critic**: the one independent reviewer of a big PR's head (ADR 0024). Here: the pi-subagents `reviewer` on Opus, or GOD's queued reviewer when that tool is missing.

## Why

The retro of #717 (owner's issue): "the critic found 4 Must-Fix in two rounds that the implementor's own checks missed: (1) a shared session state file written by two actors with only one taking session_lock; (2) a statechart whose counter was capped so its at-most-once invariant could never fail; (3) removed-listener migration: old info files without task/session were skipped and live servers killed; (4) no test of a worker reply reaching the thread. Also the critic ran as an improvised 'pi -p' because the pi-subagents subagent tool was not loaded in the worker session." The owner's rule of 6 Dec 2026 decides the layer: code keeps the hard rules and the facts; judgement calls go to the model with goals and context; a check is added when a mistake repeats.

## Locked decisions

### Q1: the critic tool: install it everywhere, check it, one named fallback

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: install + doctor + fallback to GOD's queued reviewer** | good | good | good | mixed |
| B: install + doctor only | good | mixed | mixed | good |
| C: a brief line only | mixed | poor | poor | good |

**Decision: A** (owner, 7 Dec 2026, accepted). Fact: `npm:pi-subagents` is not in `~/.pi/agent/settings.json` `packages` on the Mac (it is only in `extensionChangelogVersions`); `dispatcher/install.py` `subagent_items` pins the reviewer's model but never installs the package. B lost: an implementor outside Pi or on a machine set up later would improvise again. C lost: leaves the broken install.

### Q2: one locked writer per page session

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: the writer takes the lock itself; ask files too; a race test** | good | good | good | good |
| B: A plus a lint on direct writes | good | good | good | mixed |
| C: keep the convention, teach it | mixed | poor | poor | good |

**Decision: A** (owner, 7 Dec 2026, accepted). B lost for now: no module bypasses the writer yet; add it if a third module starts writing page files on its own or the mistake returns after this fix. C lost: the scan found a second instance (ask pages, below).

### Q3: a red twin for every model rule, checked by one test

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: a twin per rule, one test over all models** | good | good | good | mixed |
| B: skill + rubric, the critic judges | good | mixed | mixed | good |
| C: a wiki lesson | mixed | poor | poor | good |

**Decision: A** (owner, 7 Dec 2026, accepted). Whether a rule can fail is a fact TLC prints, so it is code. B lost: a fact needs no judgement. C lost: nothing fails.

### Q4: a change that retires a process or a file format

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: implementor brief + critic rubric: old-files fixture and tick test** | good | good | mixed | good |
| B: a script flags removed keys or process starts | mixed | mixed | mixed | mixed |
| C: a wiki lesson | mixed | poor | poor | good |

**Decision: A** (owner, 7 Dec 2026, accepted). Spotting a retired format is a judgement. B is the step if the critic misses a retired format again.

### Q5: a test along every message path

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: a rubric line: one test from sender to what the owner sees** | good | good | mixed | good |
| B: model replies in the click model | good | good | good | mixed |
| C: nothing more | mixed | mixed | poor | good |

**Decision: A** (owner, 7 Dec 2026, accepted). B lost: a reply is a plain hand-off with no states of its own; pick it when replies get retries or ordering.

## Routine choices

- Q6: one PR for everything (owner picked B over the recommended three tickets, 7 Dec 2026).

## What to build

### 1. The reviewer tool (Q1)

- `dispatcher/install.py`: a new `subagent_package_items()` (beside `subagent_items`) that reports when `npm:pi-subagents` is not in `packages` of `~/.pi/agent/settings.json` (`PI_SETTINGS` overrides) and whose fix appends it. `bin/sf-install` runs it like the other items, so it applies on the Mac and on brother-vm (sf-install runs there too).
- `dispatcher/doctor.py`: one line when the package is missing on this machine: "the critic's reviewer tool (pi-subagents) is not installed in Pi; run bin/sf-install".
- `bin/critic-decide`: for a big decision on a dispatcher task (today it prints "run it as your own child") and for SECOND, when the package is not in Pi's packages on the machine it runs on, or `--no-subagent-tool` is passed by the implementor, it starts GOD's queued reviewer for that head instead (the path it already uses for other projects' PRs: `review-gate.mjs spec` + `sdlc/roles/review.md`, `queue.mjs enqueue --role reviewer`, Opus medium, its own worktree from `origin/<branch>`), and prints `QUEUED <pr> at <head>: no reviewer tool here; GOD's reviewer reads this head`. Never a `pi -p`.
- `dispatcher/workers.py` `CRITIC_CHILD`: one sentence: when the `subagent` tool is not in your session, run `critic-decide ... --no-subagent-tool` and wait for the queued critic; never improvise a critic with `pi -p` or `claude -p`.

### 2. One locked writer per page session (Q2)

- `dispatcher/reviewsession.py`: `session_lock` becomes re-entrant within a process (a module-level per-session depth counter keyed by the resolved path, so a nested `with session_lock(s)` in the same process does not deadlock on `flock`). `patch_state(session, fn)` takes `session_lock(session)` itself; `sync_thread`, `_mark_handled`, `_record_answer` and `askgrill._pump`'s patches go through it. Callers that already hold the lock keep working.
- `dispatcher/askgrill.py` `create`: writes the first `state.json` through one `reviewsession` function (`reviewsession.write_new_state(session, st)`, under the lock, tmp + replace), not `write_text`.
- `dispatcher/askpage.py`: `_save` is replaced by `_update(state, ask_id, fn)` that takes a cross-process `flock` on `<asks dir>/<id>.lock` (plus the existing `_LOCK` for threads), re-reads the ask file, applies `fn`, and writes tmp + replace. `mark_opened(state, ask, now)` becomes `_update(state, ask['id'], lambda a: a.__setitem__('opened', now))`, so the tick's "opened" mark never overwrites an `answered` the hook saved meanwhile. `mark_answered` and `create`'s reopen use `_update` too.

```python
# dispatcher/reviewsession.py
class session_lock:            # flock on <session>/handle.lock; re-entrant within one process
    def __init__(self, session: Path, wait: bool = True): ...
    def __enter__(self) -> bool: ...
    def __exit__(self, *exc) -> None: ...

def patch_state(session: Path, fn: Callable[[dict], None]) -> dict: ...   # takes session_lock(session) itself
def write_new_state(session: Path, st: dict) -> None: ...                # the first write of a page session

# dispatcher/askpage.py
def _update(state, ask_id: str, fn: Callable[[dict], None]) -> Optional[dict]: ...  # cross-process lock, re-read, apply, replace
```

### 3. A red twin for every model rule (Q3)

- Convention: a model folder `M/` with `M.tla` + `M.cfg` holds one red twin per INVARIANT, as `M/red/<Invariant>.cfg` (same `.tla`, a constant that puts the bug back) or `M/red/<Invariant>.tla` + `.cfg` (a before-model). The merge-gate and routing models already have the FIXED/PROPOSED = FALSE cfgs; they move into this layout or are named by a one-line `M/red/twins.json` map `{ "<Invariant>": "<cfg path>" }` (the implementor picks one layout and uses it for all).
- `tests/test_model_red_twins.py`: for every `*.cfg` under `models/` and `docs/models/` that is not itself a twin, for every `INVARIANT` it names: a twin exists; TLC on the main cfg holds; TLC on the twin reports a violation of exactly that invariant (TLC's "Invariant <Name> is violated" line); a twin that breaks only another rule fails the test. TLC is found as in `tests/test_lifecycle_model.py` (`~/.dsh/tools/tla2tools.jar`, `JAVA`, `TLA2TOOLS`); without Java the test skips with one line, like the existing model tests.
- Twins added in this PR for the rules that lack one: `models/lifecycle` (MergeNeedsOwner, ScreensNeedPrototype, BigPRVerified, StackMergesBottomUp, ReworkCapped), `models/workspace` (WorkspaceKeptWhileOpen), `models/page-clicks/Clicks` (AnswerCarriedOutOnce, HandledMeansCarriedOut), `models/page-clicks/Listener` (AnswerCarriedOutOnce), `docs/research/sf-744-model/Guard` (WorkspaceKeptWhileOpen, CleanupKeepsUnpushed) if it is a checked model (else it is out of the scan with a one-line reason in the test). Bounded counters (Lifecycle `MaxRework`, MergeGate `moves < 2`, Routing `reopens < 2`) are read once: a rule that holds only because of a bound gets its twin from removing the guard, not the bound.
- The statechart skill (`~/.agents/skills/statechart/SKILL.md`, next to "Never weaken a rule to make it hold"): "Give each INVARIANT a red twin: the same model with the guarded bug put back, under which TLC reports that rule broken. A rule no twin breaks proves nothing." (The skill lives outside this repo; the implementor edits it in its own repo or names it Not done with a ticket.)

### 4. The rubric and the brief (Q4, Q5)

- `sdlc/roles/review.md`, Tests section, two Must-Fix classes:
  - **Retired format without old files**: a change that stops writing a file format or stops starting a process ships no fixture of the old on-disk files and no tick test over them.
  - **Message path untested end to end**: a change that adds or moves a path a message takes between actors (a click, an answer, a reply) has no test that follows it from the sender to what the owner sees.
- `dispatcher/workers.py` `IMPLEMENTOR_BRIEF`: the same two lines, as what the implementor checks before critic-decide.

## Interfaces and seams

The code blocks in 2 above, plus:

```python
# dispatcher/install.py
def subagent_package_items() -> List[Item]: ...   # ('pi reviewer tool', '<why>', fix) when npm:pi-subagents is missing from Pi's packages

# bin/critic-decide
#   critic-decide --pr OWNER/REPO#N --decision big --why "..." [--no-subagent-tool]
#   prints QUEUED <pr> at <head> ... when the tool is missing and starts GOD's queued reviewer
```

## Test plan

- `tests/test_install.py` (or the file that tests `subagent_items`): settings without `npm:pi-subagents` give one item; its fix adds it and keeps the other packages; settings with it give none.
- `tests/test_critic_decide.py`: a big decision on a dispatcher task with `--no-subagent-tool` (and with a fake `PI_SETTINGS` lacking the package) enqueues GOD's reviewer through the fake queue and prints QUEUED; with the package it prints the child instruction as today.
- `tests/test_page_clicks.py`: two real processes (the hook's `handle_pending` and the tick's `sync_replies`) on one session at once, many rounds: the answer and every reply survive; a nested `patch_state` inside `session_lock` does not deadlock. Red: fails on the pre-change `patch_state` with the lock removed from `sync_replies`.
- `tests/test_askpage.py` (or the existing ask-page tests): the tick's `attend` with a stale copy while another process answers: `answered` survives. Red: fails on today's `mark_opened`.
- `tests/test_model_red_twins.py` as above; its own red: a fixture model whose rule watches a capped counter (the #717 Clicks before `087f38e`) has no twin that breaks it, and the test fails.
- `python3 tests/run_all.py` green.

**Verification (owner rule, per ticket):** no user-level verification run: nothing the owner sees changes except the critic path, which the critic-decide test covers. **Formal:** the red-twin test is itself the formal check, and the existing `models/page-clicks/Clicks.tla` is re-run with its new twins; the PR's Formal check line names both. A new statechart is not needed: the lock change adds no states, only makes an existing step atomic.

## Risks

- Re-entrant `flock` done wrong deadlocks a hook against itself; the nested-lock test covers it.
- Twins for the lifecycle model may take real model work; a twin that breaks a different rule is caught by the test.
- critic-decide's fallback depends on GOD's queue on the machine the implementor runs on; on brother-vm the queue must be reachable (the implementor checks; if not, Not done with a ticket).

## Out of scope

- A lint on direct writes to page files (Q2 B), a script that detects retired formats (Q4 B), modelling replies (Q5 B): each is the named next step if the mistake repeats.
- Other shared JSON files written by one process only (gate, outcome, trust, needs-you): no second writer today.

## Verified facts

- Every review-page `state.json` write since #732 is under `session_lock`, taken by callers; `patch_state` itself does not lock.
- `askpage.attend` reads open asks, opens Chrome, then `mark_opened` saves the copy it read; `_LOCK` is a thread lock, and since ADR 0033 the hook (`dispatch page-event`) and the tick are separate processes.
- `docs/models/merge-gate` and `docs/models/routing` already have a FIXED/PROPOSED = FALSE cfg; `models/page-clicks` has a before-model (`Listener.tla`); lifecycle and workspace models have none.
- `npm:pi-subagents` is missing from Pi's `packages` on the Mac; this design session had no `subagent` tool.

## Deferred

None.

## Open threads

None.
