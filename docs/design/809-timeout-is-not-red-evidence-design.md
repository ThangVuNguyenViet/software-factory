# A test that runs out of time is not red evidence (sf#809)

The evidence check (`bin/dispatch test-evidence`, ADR 0029) counts a Red test that ran out of time at the commit that added it as red
evidence, reports a time-out at the PR head as "fails at the head", and leaves everything the test runner started running. After this
change a time-out is no answer: the check runs the test once more on a quieter machine, a second time-out is a problem that says so and
never sends the PR back, and every run is stopped as a whole process group. Picture: the checked statechart
`docs/design/809-timeout-is-not-red-evidence-visual.html` (proposed; all three rules hold) and its Today twin (three rules break). Model:
`docs/design/809-red-check-model/RedCheck.tla`.

Size: medium, one ticket and one PR (this issue), two parts: Part 1 the time-out (below) and Part 2 the retro signals and the mail loop,
folded in from #872 and #871 because they change the same files (owner, 5 Dec 2026: one task, one PR). Part 1 needed sf#798 (PR #808),
merged 8 Dec 2026.

## Terms

- **Red evidence**: a test the PR adds that failed on its assertion at the commit that added it and passes at the head (GLOSSARY).
  _Avoid_: red, failing test.
- **Time-out**: a test run stopped at its time limit (300 s in the evidence check). Says nothing about the behaviour (GLOSSARY, new).
  _Avoid_: timeout failure, hang, red.

## Why

The issue (filed by the sf#798 implementor, ctx_53c0abcac926): "a timeout says nothing about the behaviour, so it should be a problem
(run it again on a quieter machine), and its runner should end the test's whole process group (ADR 0035 items 1 and 9)". ADR 0035
item 9 (owner, 7 Dec: "agree all"): a step killed by its time limit counts as failed and is re-run on a quieter machine. For the red
check "failed" is the outcome it wants, so here a time-out must mean "no answer".

## Locked decisions

All four answered by the owner on 7 Dec 2026 by accepting the recommendation.

### Q1. What a timed-out Red test becomes

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. A problem: "ran out of time at <commit>, says nothing about the behaviour; run it again". Same at the head with its own wording** | good | good | good | good |
| B. A "not checked" note, like a missing runner | mixed | poor | poor | good |
| C. Leave it red | poor | poor | poor | good |

**A.** B lets a PR merge with a Red test nobody saw fail; C is the bug.

### Q2. Who runs a timed-out test again, and where

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The check itself, once, on the first other machine whose spawn gate allows (PR #808's re-run); waits for #808** | good | good | mixed | mixed |
| B. Once more on the same machine | good | mixed | good | good |
| C. No automatic re-run; the problem says to run it again | mixed | good | good | good |

**A.** One re-run path for the gate and the evidence check, per the owner's 7 Dec rule. B: a still-busy machine times out twice. C:
an agent has to remember it.

### Q3. A time-out found while the critic runs the check

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Never sends the PR back; the check exits naming the time-out and whoever ran it runs it again** | good | good | mixed | good |
| B. Sent back like any evidence problem | poor | mixed | good | good |

**A.** The implementor cannot fix a busy machine in code. A test that truly hangs keeps timing out and can never finish as evidence.

### Q4. How a run is stopped, and which commands

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The evidence check's runs (red check and mutation run) each in their own process group; the whole group stopped at the limit: TERM, 5 s, KILL** | - | good | good | good |
| B. A, plus every timed command in the dispatcher | - | good | mixed | mixed |

**A.** Test runners (npx, vitest, flutter) leave children; git, gh and short installs rarely do, and the per-machine sweep (ADR 0035
item 7) catches the rest.

## Verified facts

- Reproduced on main (`db66105`): `redcheck.sh(['sleep','5'], '.', timeout=1)` returns `124, "sleep could not run: Command ... timed
  out after 1 seconds"`; `WRONG_REASON` and `runner_missing` do not match it, so `check()` records it as the red line and goes on to
  the head. `sh(['sh','-c','(sleep 30 &); sleep 30'], timeout=1)` left both `sleep 30` running.
- At the head, a time-out exits non-zero, so `check()` writes "fails at the head".
- `bin/dispatch test_evidence` sends any problem at the verify step to `verify_failed` (back to the implementor).
- PR #808 (sf#798, open): `libexec/rerun.py` `elsewhere(command, seconds, env, install, base, gate)` bundles **HEAD** and runs the
  command at the clone's root; `run_on` returns `EXIT_TIMED_OUT` (124) on a time-out. `bin/ship run_gate` stops a process group with
  TERM, 5 s, KILL.
- Model (`RedCheck.tla`, TLC): Today (`Fixed = FALSE`) breaks TimeoutNotRed (time limit at the commit, then passes at the head:
  counted as red), NoOrphans (one step) and TimeoutNamed (time limit at the head reported as "fails at the head"); the proposed model
  (`Fixed = TRUE`, one re-run per slice) holds all three. Today is each rule's red twin.

## Interfaces and seams

```python
# dispatcher/redcheck.py
TIMED_OUT = 124

def sh(argv, cwd, timeout=300) -> tuple:
    """(exit code, output). Starts argv in its own process group (start_new_session=True); at the limit sends TERM to the group,
    waits 5 s, then KILL, and returns (TIMED_OUT, '<argv0> ran out of time after <n> s: ...') whatever the runner printed or exited."""

def check(repo_dir, body, base, head, run=sh, rerun=elsewhere_for_slice) -> Result:
    """Unchanged, except: a run that returns TIMED_OUT at the commit or at the head is run once more with `rerun`; its result decides.
    A second time-out, or {'machine': None}, adds a problem:
      '<test> ran out of time at <sha9> (and again on <machine> | no quieter machine: <why>): a time-out says nothing about the
       behaviour; run test-evidence again when a machine is quieter'
    and marks the Result timed_out=True (never red evidence, never 'fails at the head')."""

@dataclass
class Result:
    ...
    timed_out: list = field(default_factory=list)   # the tests whose problem is a time-out only

# libexec/rerun.py (PR #808) gains a commit and a folder, so one test can run elsewhere at the commit that added it:
def elsewhere(command, seconds, env, install, base, gate=None, sha='HEAD', cwd='') -> dict:
    """... returns {'machine', 'exitCode', 'seconds', 'output'} (output added) or {'machine': None, 'why'}."""
```

```python
# bin/dispatch test_evidence: at verify, a problem list made only of time-outs does not call verify_failed;
# the command exits 2 naming them, so the critic (or the implementor) runs it again.
if task.step == 'verify' and not facts['timed_out_only']:
    verify_failed(config, task, 'test evidence: ' + why)
```

`dispatcher/mutation.py` keeps calling `redcheck.sh`, so its runs get the process group too. Nothing else in the dispatcher changes
(Q4 A).

## Test plan

Evidence kind (a): red-then-green tests in `tests/test_test_evidence.py` (and a new `tests/test_redcheck_timeout.py` if it reads
better), each committed red before the code:

1. A fake `run` that returns `TIMED_OUT` at the adding commit and a `rerun` that times out again: the slice is a time-out problem, not
   red evidence (TimeoutNotRed, Today's bug path 1).
2. Same at the head: the problem says "ran out of time", never "fails at the head" (TimeoutNamed).
3. A `rerun` that fails on the assertion at the commit: the slice is red evidence as normal; a `rerun` that passes: "passes at the
   commit that added it" problem.
4. `rerun` returns `{'machine': None, 'why': ...}`: a time-out problem naming why.
5. Real process test: `sh(['sh','-c','(sleep 30 &); sleep 30'], cwd, timeout=1)` returns `TIMED_OUT` and leaves no `sleep 30` of its
   group running (NoOrphans; it fails on main, as reproduced).
6. `test_evidence` at the verify step with only time-out problems does not call `verify_failed`; with a time-out plus another problem
   it does.

Formal check (c): the model `docs/design/809-red-check-model/RedCheck.tla` with `today.cfg` (each rule breaks: the red twin) and
`proposed.cfg` (all hold). The implementor replays `paths.json` of the proposed model against `redcheck.check` with fakes (statechart
skill, "Paths become tests"); tests 1 to 4 are those paths. No user-level verification run: nothing the owner sees changes except the
problem's wording.

## Out of scope

- Every other timed command in the dispatcher (checks, installs, bench, gh, git): Q4 B, rejected for now.
- The ship gate's own time-out handling: PR #808.
- Changing the 300 s limit.

## Risks

- The re-run clones and installs on another machine: minutes per timed-out test. Rare by nature (a time-out); bounded to one re-run.
- Depends on PR #808 landing first; the `elsewhere` signature change touches its file.

## Deferred

None.

## Open threads

None.


# Part 2: retro signals that fire on clean tasks, and a failed send in the mail loop (#872, #871)

Folded in on 8 Dec 2026. Retros run on clean tasks because four signals read free text or file overlap, and a send that fails while
the dispatcher reads its mail ends the reading of the whole delivery. Today: `docs/design/809-retro-signals-today.html` (the four
false signals marked). Decided by the owner on 8 Dec 2026 on the design page (round 3), accepting every recommendation.

## Why

#872 (retro of #660, merged clean): "Retro friction signals give false positives, so retros run on clean tasks." #871 (retro of #656):
the trigger blamed PR #666 for a cancelled sync job and named PR #624, merged 12 hours earlier, as the later fix; and "a new external
call (orca send, gh, ssh) in the mail path without a failing-call test" ended the reading of a delivery.

## Locked decisions

### Q6. When a later PR counts as "fixed it later"

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Only a fix PR that names the task (#n) or the merge commit, and merged after the task's merge; shared files no longer count** | good | good | mixed | good |
| B. Keep shared files minus a hub-file list, require the later merge | mixed | mixed | mixed | mixed |

**A.** Factory fix PRs name their task. A fix that forgets to name it is missed; the one-in-five sample still sees some.

### Q7. Where "critic Must-Fix" comes from

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The critic's recorded verdict: a findings file for the task's PR with at least one item; no text reading** | good | good | good | good |
| B. Drop the signal | good | good | good | good |
| C. Comments with a Must-Fix count above zero | mixed | mixed | mixed | good |

**A.** The record exists and is exact (`review-gate.mjs verify` writes `<GOD state>/findings/<pr key>_<head>.json` only on a must-fix
verdict, with its `mustFix` list).

### Q8. What counts as "sent back at the merge gate"

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Only the owner's Send back and a failed verify, read the way the rework counter reads them; a merge conflict or a moved head never counts** | good | good | good | good |
| B. Keep counting conflict hand-backs | poor | poor | good | good |

**A.** One reading of "sent back" for the counter and the retro (owner, 6 Dec 2026: conflict hand-backs are not rework).

### Q9. When CI on the merge counts as failed

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Only a completed run that ended failure or timed out; cancelled, skipped and running runs say nothing** | good | good | good | good |
| B. A, plus a list of ignored jobs in dispatcher.yaml | good | good | mixed | mixed |

**A.** A cancelled run was replaced, not failed; the 7-day check reads again.

### Q10. A send that fails while the dispatcher reads its mail

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. One guard per mail in each mail loop (the event loop and the question relay): a failed mail is a line and unhandled, so it reaches GOD; the next mail is read. One test per loop, shared failing Orca and GitHub fixture** | good | good | good | good |
| B. A test and a catch per call site | good | good | mixed | poor |
| C. A and B | good | good | good | poor |

**A.** The loop guard covers call sites added later.

## Verified facts

- `retro.friction()` on #660's comments returns `['sent back at the merge gate', 'critic Must-Fix']`; `ledger.returns_of()` on the same
  comments returns `()`. The text that matched: "critic ... no Must-Fix" and "dispatch: merge-gate -> build: merge conflict with main".
- PR #624 ("Fix: tick error ... (#623)") merged 2026-12-06T04:42Z; #660's PR #680 merged 16:19Z and #656's PR #666 16:25Z the same day.
  `later_fix` searches `merged:>=<day>`, so a PR merged earlier that day passes, and `mine & touched` matched on `bin/dispatch`.
- The only check run on 92ca019 (#666's merge) is `sync`, status completed, conclusion cancelled; `ci_failed` counts `cancelled`.
- `bin/dispatch event()` calls `event_one()` for each mail with no guard; `askrelay.relay()` loops over mails with no guard around
  `askpage.create`, `on_escalation` or `ask_stopped`'s send (which itself catches `OrcaError`).

## Interfaces and seams

```python
# dispatcher/outcome.py
def later_fix(repo, task_number, pr, merge_sha, since, gh=_gh) -> Optional[str]:
    """A merged PR with 'fix' in its title whose title or body names '#<task_number>' or the merge sha (full or 7+ chars), merged after
    `since` (mergedAt compared, not the day). `files` is no longer an input."""

def ci_failed(repo, sha, gh=_gh) -> Optional[str]:
    """Only runs with status 'completed' and conclusion 'failure' or 'timed_out'."""

# dispatcher/retro.py
def friction(comments, labelled=False, must_fix=0, returns=()) -> List[str]:
    """'sent back at the merge gate' and 'failed verify' / 'more than one rework' from `returns` (ledger.returns_of, the counter's own
    reading); 'critic Must-Fix' only when must_fix > 0. No regex over comment text."""

def must_fix_count(state, repo, pr) -> int:
    """Items in the newest findings file for the PR (<state>/findings/<owner>_<repo>_<pr>_<head>.json); 0 when none."""
```

`ledger.parse_task` passes `returns=returns_of(...)`; the Must-Fix count is read where the retro is decided (`bin/dispatch
start_retro`, on this Mac, which has GOD's state) and folded into `task.friction` there, since `parse_task` has no state folder.

```python
# bin/dispatch event(): each mail guarded
try:
    line, tick_after = event_one(config, state, piece)
except Exception as err:      # one mail's failure never ends the delivery (#871)
    line, tick_after = {'action': 'event', 'handled': False, 'error': str(err)[:300]}, False
# dispatcher/askrelay.relay(): the same guard around each mail's body; a failed mail is returned as a line on stderr
```

## Test plan

Evidence kind (a), red-then-green, in `tests/test_dispatch_outcome_trust.py`, `tests/test_dispatch_retro.py` and
`tests/test_dispatch_delivery.py`:

1. Clean-task fixture: a fix PR touching `bin/dispatch` and not naming the task is not a later fix; one naming `#n` and merged after is;
   one naming `#n` merged before the task's merge is not.
2. `ci_failed` with a completed cancelled run says nothing; a completed failure does; an in-progress run says nothing.
3. `friction` on #660-like comments ("no Must-Fix", a conflict hand-back) is empty; with a findings file of one item it names
   'critic Must-Fix'; with an owner Send back it names 'sent back at the merge gate'.
4. A delivery of three mails whose second raises (a fake Orca and GitHub that fail): the first and third are handled, the second is
   `handled: false` with its error, and the event-block hands it to GOD. The same for `askrelay.relay`.

No formal model and no user-level verification run: these are single decisions on facts, not a flow; the retro page is unchanged.

## Out of scope

- The reviewer not loaded in the implementor's Pi session, and the full disk on #660's run (environment, noted in #872).
- `weekly.py`'s check-run reading (a report, never a retro trigger).
