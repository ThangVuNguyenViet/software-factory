# The workspace guard fails closed (sf#744)

Design doc and spec for sf#744, from the design session of 7 Dec 2026. The critic at sf#726 found two holes in what ADR 0030 built: the hook that refuses a hand removal of an open task's workspace lets the removal run when its check gets no answer (Orca or GitHub errors or times out), and the cleanup (wt-cap) force-deletes a closed task's dirty workspace whose branch has no upstream, though its commits are on no remote. The fix: the check gives three answers (open task, not a task's, cannot tell) and both hooks refuse on anything but "not a task's"; and the cleanup counts "no upstream and not in main" as unpushed. A checked model (TLC) shows main today breaking both rules and the fix holding them: `docs/research/sf-744-model/` (the build moves it to `models/guard/`, as sf#701 did for `models/workspace`).

STATUS: spec approved by the owner (7 Dec 2026, 02:50 UTC, grill page round 1: accepted the recommendation on Q1 A, Q2 A, Q3 A and "Approve spec"). The visual is `docs/guard-fail-closed-visual.html`.

## Terms

- **hand sweep**: any removal of workspaces run by an agent or a person instead of the dispatcher's cleanup (GLOSSARY). Avoid: cleanup.
- **open-task check**: `libexec/wt-cap --open-task SELECTOR`, the one place that decides whether a removal target is an open task's workspace; both hooks call it. Avoid: resolver (in owner-facing text).
- **selector**: what `orca worktree rm --worktree` takes (`path:`, `name:`, `branch:`, `id:`, `issue:`, `identity:`, `folder:`). Only `path:` and `id:` carry a path; every other form names a workspace only Orca can find. Avoid: path (for a selector).
- **cannot tell**: the check's third answer: Orca or GitHub did not answer (error, timeout, unreadable output) and the folder could not be read on disk. Avoid: unknown, error.

## Why

The critic at sf#726 (P3, twice): "when libexec/wt-cap --open-task or orca worktree show errors or times out, the removal is allowed"; "wt-cap still force-deletes a closed task's dirty workspace whose branch has no upstream". ADR 0030 says a workspace lives until its task is closed and nothing in it is unpushed; both holes break it on a bad day (Orca restarting, the VM's tunnel down, GitHub rate-limited).

## Verified facts (7 Dec 2026, on main 42852d8)

- Reproduced (1): `orca worktree rm --worktree issue:744` through `hooks/claude/git-guardrail` exits 0 when the check fails (`GUARDRAIL_WT_CAP=/usr/bin/false`) and when Orca fails (`WT_CAP_ORCA=/usr/bin/false`). The Claude hook returns None on `OSError`/timeout and on any exit other than 0-with-a-tab; the Pi hook `continue`s on any non-zero status (`hooks/pi/git-guardrail.ts#workspaceBlock`).
- In wt-cap, `orca_show` returns None both for "Orca found nothing" and for "Orca failed", so `open_task` cannot tell them apart. Orca's own answer separates them: `orca worktree show --json` prints `ok: false, error.code: "selector_not_found"` (exit 1) when nothing matches.
- `issue:`, `identity:` and `folder:` selectors depend on Orca alone: with Orca down `open_task` has no names to match and says "not a task". `path:` and `id:` are read on disk too (folder name and branch), which needs no Orca for a local folder.
- A GitHub read that fails already counts as open (`task_state` None is not "closed"): no change needed there.
- Reproduced (2) by reading `judge`: a dirty workspace with no upstream skips the unpushed test and returns "uncommitted files, task closed", which `--save-leftovers` force-deletes after a patch of the uncommitted files only. Its commits stay on the local branch (Orca and git keep the branch without `--delete-branch`), on one machine, with nobody told.
- `orca worktree rm` refuses `current` and `active` itself ("needs an explicit workspace"), so the check need not resolve them.
- `libexec/ship-merge` (`__call__`, `git worktree remove --force`) and `libexec/ui_baseline.py` (`_promote`) remove only the `tempfile.mkdtemp` worktree each made a few lines above, never a task's workspace; they run as subprocesses, which the agent hooks never see. They stay as they are and are `outside` lines of the model.
- Selector parsing lives only in the two hooks and `wt-cap --open-task` (grep for `path:`, `issue:`, `identity:`, `folder:`, `--worktree`).

## Decisions (owner accepted all recommendations, 7 Dec 2026)

**Q1: When the check cannot tell, the removal is refused, except a local folder it can read on disk.** The message names what failed and that a retry or the cleanup is the way (`libexec/wt-cap --repo <repo> --orca`). Rejected: refuse even a readable local folder when Orca is down (blocks removing an unrelated scratch worktree for no gain, since the folder's name and branch are what make it a task's); keep failing open (the hole).

**Q2: The cleanup keeps a dirty workspace whose branch has no upstream and is not in main**, reported as "uncommitted files and unpushed commits (no upstream)", never forced. Rejected: also save the commits (`git format-patch main..HEAD`) and delete (a second save path to test and to find again later, for a case the owner can push or close himself).

**Q3: One shared check, three answers, and table tests.** Both hooks call `wt-cap --open-task`; it exits 0 (open task, prints `<task>\t<checkout>`), 1 (not a task's, or Orca says the selector matches nothing) or 3 (cannot tell, prints the reason); the hooks allow only exit 1. Tests run every selector form and every failure mode through both hooks. Rejected: a lint against reading a selector as a path (only three places parse selectors; the table test is the check that fails).

## Interfaces and seams

```python
# libexec/wt-cap
class CannotTell(Exception): ...                      # Orca or GitHub gave no usable answer

def orca_show(selector, environment=None):
    """(path, branch, repo) when Orca resolves it; None when Orca says selector_not_found;
    raises CannotTell on a non-zero exit with another error, a timeout, OSError or unreadable JSON."""

def open_task(selector, environment=None):
    """(task, checkout) | None; raises CannotTell when the selector needs Orca (issue:, identity:, folder:,
    name:, branch:, a path on another machine) and Orca cannot tell. A local folder read on disk needs no Orca."""

# wt-cap --open-task SELECTOR [--environment E]
#   exit 0 + "<owner/repo#n>\t<checkout>"   open (or unreadable) task's workspace
#   exit 1, silent                           not a task's workspace / nothing matches
#   exit 3 + "cannot tell: <reason>"         on stdout

def judge(...):   # the no-upstream branch
    #   dirty and (unpushed vs upstream, or no upstream and HEAD not in base) -> 'uncommitted files and unpushed commits'
```

```python
# hooks/claude/git-guardrail
def open_task_refusal(selector, machine) -> str | None:
    """None only when wt-cap exits 1. Exit 0: the open-task message. Anything else (exit 3, other exit, OSError,
    timeout, exit 0 without a tab): 'cannot tell whether <selector> is an open task's workspace (<reason>); retry,
    or leave it to the cleanup: libexec/wt-cap --repo <repo> --orca'."""
```

```ts
// hooks/pi/git-guardrail.ts
export function workspaceBlock(command, cwd, env): string | null   // same three-way rule as the Claude hook
```

## Test plan

- `tests/test_git_guards.py` and `hooks/pi/git-guardrail.test.mjs`: one table over selector forms (`path:`, `name:`, `branch:`, `id:<repo>::<path>`, `issue:`, `identity:`, `folder:`, a relative path, `cd <ws> && git worktree remove .`, `git -C <dir> worktree remove x`) times check answers (open, not a task, exit 3, exit 2, timeout, missing binary, exit 0 without a tab): only "not a task" runs.
- `tests/test_wt_cap.py`: `--open-task` with a fake Orca that answers a match, `selector_not_found`, another error, a timeout, junk: exits 0, 1, 3, 3, 3; a local `path:` folder with Orca down still answers 0 or 1 from disk; `issue:` with Orca down answers 3.
- `tests/test_wt_cap.py`: a closed task's dirty workspace on a branch with no upstream and commits not in main is refused with `--save-leftovers`; the same with HEAD in main is saved and deleted as today.
- Model: `models/guard/Guard.tla` with `today.cfg` (breaks both rules) and `Guard.cfg` (holds them), run in the suite like `models/workspace`; `statechart handlers` over the hooks and wt-cap; each action's shortest path in `paths.json` replayed against the code (the fake-Orca test above).
- Mutation check: flip the hook's "allow only exit 1" to "block only exit 0" and the table test goes red.

## Verification

Formal model: yes, the checked TLC model above, because a guard that fails open is exactly the kind of costly, rare-path bug a model catches (ADR 0030's model left the check's failure out). User-level verification run: no; the hooks and the cleanup are agent-facing, with no screen or owner flow.

## Size

Small: one ticket (this issue), three files and their tests plus the model; builds in one implementor session.

## Out of scope

- Refusing a hand removal of a closed task's workspace that holds unpushed commits: Orca and git keep the branch, so no commit is lost; ADR 0030's hook is about open tasks.
- A lint for selector parsing (Q3).
- `ship-merge` and `ui_baseline.py` scratch worktrees (verified above).

## Risks

- A long Orca outage blocks hand removals of task-named folders on other machines; the cleanup removes them later, and a person can still run the command outside an agent session.
- Orca changing its `selector_not_found` code would turn "nothing matches" into "cannot tell" (refuse): safe direction.
