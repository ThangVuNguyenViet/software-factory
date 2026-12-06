# Parallel PRs stop colliding in bin/dispatch, and a conflicting PR goes back before the owner's Merge (#685, #687)

Design session for ThangVuNguyenViet/software-factory#685, with #687 folded in by GOD. Grilled on 6 Dec 2026; the owner accepted every recommendation. Decisions are in ADR 0031 (`docs/adr/0031-commands-in-their-own-files-and-a-pre-merge-check.md`); the words are in GLOSSARY.md (Dispatcher code). The merge-gate picture is a TLC-checked statechart (`docs/dispatch-parallel-prs-visual.html`).

Size: medium, three tickets (below). Each ticket is built by its own implementor, briefed from its issue and this doc.

## Terms

- **Command module**: one file under `dispatcher/commands/` holding one `dispatch` command: name, usage lines, arguments, run function. Avoid: plugin, subcommand file.
- **Collision point**: a line or block every PR of a certain kind has to edit, so two such PRs open at once always conflict. Avoid: hotspot.
- **Pre-merge check**: the dispatcher reading GitHub's mergeable state for a PR waiting at the merge gate, before the owner's Merge click. Avoid: mergeability gate.
- **Safe send**: a message to a worker that reports whether it was delivered instead of stopping the tick. Avoid: try-send wrapper.

## Why

PR #680 (#660, the judge) was approved, then its merge failed with a conflict: #664 (should-fix) and #661 (bench) had each added a name to the same one-line import of 45 modules (`bin/dispatch:101`) and lines to the same usage block. The implementor spent an extra build and verify round. bin/dispatch had 77 commits in 7 days; 122 of their edits were in `main()`, about 56 in the usage text and the import line. #613 sat at the merge gate already conflicting until the owner pressed Send back himself (retro PR #616). From #687 (retro of #656): one undeliverable message to a worker (machine unreachable) stops the whole mail delivery; 10 callers of `workers.send` in bin/dispatch let the error escape; the dry run's stand-in for `workers.send` takes different arguments from the real one.

## Locked decisions

### 1. A command is a file (q1)

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: one file per command in `dispatcher/commands/`, discovered; usage generated; tick stays** | good | good | mixed | good |
| B: A plus the tick's steps as ordered hooks | good | mixed | poor | good |
| C: commands stay; one import per line; usage from argparse help | mixed | mixed | good | good |

**A.** Only A makes a new command touch nothing but its own file. B lost: the tick's step order matters and no conflict has been seen there (reopen if a retro shows a conflict inside `tick_task` or `tick`). C lost: a new command still edits `main()`. A's risk: one large move while #663, #669, #670 are open; their implementors merge main and move their commands.

### 2. Pre-merge check (q2)

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: check every tick at the merge gate and before the page opens; conflicting goes back to build** | good | good | good | mixed |
| B: check once when the page opens | mixed | mixed | mixed | good |
| C: no check; failed-merge hand-back only | poor | mixed | mixed | good |

**A.** Pages wait hours, so B misses most conflicts; C keeps the #680 extra round after the click. Cost: one GitHub read per waiting PR per tick, skipped by the change gate when neither the PR head nor main moved. B would win if GitHub's rate limit is hit.

### 3. Safe send (q5)

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: `workers.try_send` returns delivered or not; every caller does its fallback; a test fails on a plain send** | good | good | good | good |
| B: `send` never fails, logs quietly | mixed | poor | poor | good |
| C: guard the tick per task only | mixed | mixed | mixed | good |

**A.** A lost Send back or answer is a lost owner decision; each caller must keep it for the next tick. B hides exactly that; C keeps other tasks going but still drops this one's message.

## Routine choices

- q3: Split `tests/test_dispatch_tracer.py` by command as the commands move. Left alone: after-merge steps (three lines in `after_merge()`), dispatcher.yaml (edited by meaning), AGENTS.md and WORKFLOW.md (prose).
- q4: The guard test checks the shape (no command defined in bin/dispatch, each module has its contract, unique names), with a message naming `dispatcher/commands/<name>.py`. The issue's 200-character import-line test is not written.
- q6: Also in the safe-send ticket: the dry-run stand-ins take the real signatures (tested for every stand-in); #666 Should-Fix P2 (only mail the dispatcher cannot handle reaches GOD's chat, tested per kind of mail) and P3 (a quoted mail header inside a log tail no longer splits the mail).
- q7: Three tickets: 1 pre-merge check and 2 command move start now; 3 safe send is blocked by 2 (stacked on 2's branch once 2 is ready, ADR 0028).
- q8: While a waiting PR is updated, its page stays open with "Updating with main" at the top and Merge off. When the new head is verified, Merge comes back on the same page if the PR's own change (patch-id) is unchanged; otherwise the page is rebuilt for the new head.

## Verified facts

- `tests/run_all.py` finds tests by glob; no hand-edited list.
- `loop/scripts/after_merge.py` has no judge, should-fix or retro list; those run from `after_merge()` in bin/dispatch (`shouldfix.file_all`, judge, `start_retro`).
- `bin/ship` has three commands (merge, review-page, gate) and rarely changes.
- `tests/test_dispatch_tracer.py`: 44 commits in 7 days.
- The failed-merge path (`merge_failed`, bin/dispatch ~401) already hands a conflict back to build once per head and keeps the owner's Merge; a moved head goes back to verify.
- `workers.send` plain callers in bin/dispatch: lines ~311, 346, 531, 544, 936, 976, 1245, 1349, 1394, 1908. `dispatcher/dryrun.py:53` stubs `workers.send` as `lambda ref, subject, body_file` while callers pass `task_id=`.
- TLC model (`docs/models/merge-gate/MergeGate.tla`, with `today.cfg`, `proposed.cfg` and the chart view): today breaks "no Merge click lands on a conflict a tick has already seen" in 4 steps (another PR merges, the head is verified, a tick sees nothing, the owner clicks Merge); the proposal holds; no deadlock either way. Bounds: at most 2 moves of main.

## Interfaces and seams

Command module (ticket 2):

```python
# dispatcher/commands/judge_record.py
NAME = 'judge-record'
USAGE = """dispatch judge-record <owner/repo#n> --efficiency L --spec-fit L ...
    the sampled judge's labels for a merged task (#660)"""

def add_arguments(p: argparse.ArgumentParser) -> None: ...
def run(args: argparse.Namespace, ctx: 'dispatcher.commands.Context') -> int: ...
```

```python
# dispatcher/commands/__init__.py
@dataclass(frozen=True)
class Context:          # what main() builds once: config path, state dir, the loaded config and task lookup
    config_path: str | None
    state: Path
    def config(self) -> steps.Config: ...
    def task(self, task_id: str) -> ledger.Task: ...

def discover() -> list[ModuleType]:   # every module in the package with NAME, USAGE, add_arguments, run; sorted by NAME; duplicate NAME raises
def usage() -> str:                   # bin/dispatch's help, built from USAGE of each module
```

`bin/dispatch` keeps the tick and its helpers; `main()` becomes: build the parser from `discover()`, build `Context`, call `module.run(args, ctx)`. Helpers a command needs from the tick (`tick_now`, `say`) move to a module the commands import (e.g. `dispatcher/tickapi.py`) or are passed on `Context`; the implementor picks the smaller seam. Each module imports only what it uses, one import per line.

Pre-merge check (ticket 1):

```python
# dispatcher/merge.py
def mergeable(repo: str, pr: int | str) -> Literal['clean', 'conflicting', 'unknown']:
    """gh pr view --json mergeable: MERGEABLE -> clean, CONFLICTING -> conflicting, UNKNOWN or a read error -> unknown."""
```

In bin/dispatch's tick, for a task at merge-gate with a PR, before `open_for_owner` and on each tick it waits: `conflicting` → the same hand-back as `merge_failed`'s conflict branch (once per head, `ledger.CONFLICT_NOTE`, back to build, the owner's Merge, if given, stands); `unknown` → wait; `clean` → go on. The review page server (`review-serve`) shows "Updating with main" and disables Merge while the task is not at merge-gate with a verified head; on return, Merge is enabled again when `task.patch == artifacts['reviewed-patch']`, else the build worker rebuilds the page for the new head.

Safe send (ticket 3):

```python
# dispatcher/workers.py
def try_send(ref: WorkerRef, subject: str, body_file: Path, task_id=None) -> bool:
    """send(), but an OrcaError or OSError returns False (logged with the task id) instead of raising."""
```

Each caller does its fallback on False: keep the message (artifact or outbox) and retry next tick, or say it on the owner's page when the worker is gone.

## Test plan

- Ticket 1: the TLC model in `tests/` (statechart skill: each action names its handler; `handlers` check over bin/dispatch and dispatcher/merge.py; every path in paths.json replayed against `tick_task` with a fake `gh` returning MERGEABLE/CONFLICTING/UNKNOWN); a test that a conflicting PR at merge-gate goes to build before any Merge click and only once per head; UNKNOWN waits; the review page shows "Updating with main" with Merge disabled; an unchanged patch-id keeps the page, a changed one asks for a new page. Verification run: a live check on a throwaway PR made to conflict while its page waits.
- Ticket 2: the guard test (q4) with its failure message; a test that `dispatch --help` lists every command once; every existing `tests/test_dispatch_*.py` passes unchanged in behaviour; the tracer file split per command; `python3 tests/run_all.py` green. No formal model (no state change).
- Ticket 3: the AST test (no plain `workers.send(` outside `dispatcher/workers.py`); a test per caller that a False delivery keeps the message and the tick goes on for other tasks; the signature test for every dry-run stand-in (`inspect.signature`); P2 tested per kind of mail; P3 with a recorded log tail.

## Tickets

1. **Pre-merge check at the merge gate** (q2, q8). Starts now. Formal model: yes (statechart, it moves between states and a wrong move costs the owner a click).
2. **Each dispatch command in its own file** (q1, q3, q4). Starts now. No formal model; the guard test and the full suite.
3. **Safe send and the rest of #687** (q5, q6). Blocked by 2; stacks on 2's branch once 2 is ready.

## Out of scope

- The tick's own steps (`tick_task`, `tick`, housekeeping) stay in bin/dispatch in their current order.
- After-merge steps, dispatcher.yaml and the docs are not split.
- Updating a PR that is only behind main (not conflicting): GitHub merges it as is; no update, no re-review.

## Risks

- The move conflicts with every open PR that edits bin/dispatch; their implementors resolve it (never the owner).
- GitHub reports UNKNOWN for a while after main moves; the check waits, so a page may wait a tick longer.
- A conflict that appears between the last check and the click still takes today's failed-merge path.

## Deferred

None.

## Open threads

None.
