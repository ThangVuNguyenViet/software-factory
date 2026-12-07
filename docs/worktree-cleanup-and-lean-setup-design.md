# Worktree and disk cleanup, and a leaner worktree setup (#665)

The dispatcher's 10-minute cleanup ticker (`libexec/wt-cap`, run on every machine by `dispatcher/wtcap.py`) learns two more rules: it removes a worktree whose issue is closed (with every ticket it filed) once no agent has worked there for an hour, and an orphan worktree untouched for 7 days, saving the leftovers of both first. A disk hold in the capacity check runs the cleanup on that machine at once, then prunes the pnpm store and deletes build output in idle worktrees if it still holds. paino gets carehub's lean checkout in its Orca setup. Decision record: ADR 0038. **Update 7 Dec:** the closed-task rule (Q1) already landed through sf#701 (ADR 0030, a workspace lives until its task closes; unpushed work is refused, never forced, sf#744), so ticket 1 is the orphan rule only. Diagram of the flow: the grill session's visual (v1), on brother-vm at `~/.grill-with-ui/sessions/home-azuraith-Workspace-software-factory/20261206-074435/visual.html`.

Size: medium, split into three tickets because it spans two repositories and two independent changes (see Tickets).

## Terms

- **Finished worktree**: its PR merged, or its issue is closed and every child ticket closed, and no agent has worked in it for an hour. Avoid: stale, dead worktree.
- **Orphan worktree**: a folder git lists as a worktree that Orca does not list. Avoid: zombie, leftover.
- **Leftovers**: uncommitted files (a patch) and unpushed commits (a git bundle) saved under `~/.orca/bots/god/leftovers` before removal. Avoid: backup.
- **Unique bytes**: what a worktree adds beyond the pnpm store and git objects (files with one link). Avoid: worktree size.
- **Capacity check**: the per-machine RAM, CPU and disk reading that allows or holds a start (the GLOSSARY term; the script is `spawn-gate.sh`).

## Why

Owner, 6 Dec 2026 (GOD chat): "do we rely on Orca, or should we have a ticker ... making sure that we clean up after use so we have room for more workers? ... did we make sure that the setup scripts per workspace per worktree on per VM is SOTA set up? making sure that it uses the minimal resource as much as possible (I remember pnpm ...) so we can have N worktree without having xN disk space growing".

## Verified facts (brother-vm, 6 Dec 2026)

| Item | Measured | Recommendation (decided) |
| --- | --- | --- |
| Who cleans | Dispatcher housekeeping runs `wt-cap` every 10 min on local and brother-vm (and my-pc), no model call | Keep the ticker; add rules (Q1, Q2) |
| What `wt-cap` removes | Only worktrees whose branch has a merged PR; everything else refused | Add the closed-issue and orphan rules |
| Worktrees never removed | Grill, prototype, retro (no PR). 6 belong to closed issues: carehub#1148, paino#144, software-factory#634, #638, #642, #647 | Removed by the closed-issue rule |
| Over cap | software-factory: 18 worktrees, cap 12 | Falls with the new rules |
| Orphans (not in Orca) | 8: carehub `_reserve-3d302fec`, `_reserve-aae0b187` (~464 MB unique each), `vm-full-gate` (~1.5 GB, a 987 MB scorer); software-factory `_reserve-096fad92`, `_reserve-e6b11636`, `sf-917-rule-pointer`, `sf-archify-graphs` (unpushed), `sf-merge-train-vm` (unpushed). Most from 26 Nov | Removed after 7 days quiet, leftovers saved |
| pnpm store | 3.5 GB at `~/.local/share/pnpm/store/v11`, pnpm 12.23, same ext4 volume as the worktrees | Already shared |
| node_modules | Hard-linked to the store: a carehub `node_modules` has 48,256 linked files, 62 of its own; classic layout (~16k entries per package folder) | No change (global virtual store not picked) |
| Unique bytes per worktree | carehub with lean checkout 94 MB, full 464 MB (docs/wayfinder 152 MB, tenants/kfc assets 109 MB); paino 213 MB, with a Flutter build 590 MB (build/ ~280 MB); recsys 19 to 33 MB | Lean checkout for paino |
| Disk on brother-vm | 306 GB free on /home, 42 GB on / | VM is not short |
| Capacity check | Holds below 6 GB free; nothing reacts to the hold until the next housekeeping, which only removes merged worktrees | Clean at once on a disk hold (Q3) |
| Mac | **Not measured**: brother-vm has no way into the Mac. Per `orca.yaml` the Mac store is `~/Library/pnpm/store/v10` with APFS clones; the Mac had 4 GB free on 4 Dec | Ticket 1's verification run measures it |

Not offered: symlinking `node_modules` from the main checkout (breaks when two branches have different lockfiles).

## Locked decisions

### Q1. Which rule removes a worktree that never gets a PR?

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Same ticker: issue closed and every child closed, no agent working (idle 1 h), leftovers saved** | good | good | mixed | good |
| B. Dispatcher removes it when it closes the task | mixed | mixed | good | good |
| C. Orca automation, an agent decides | good | mixed | poor | poor |
| D. Orca's removal by hand | poor | mixed | good | good |

**A**, accepted by the owner. B misses issues closed by hand or by other sessions. C is a hidden model call for a rule that fits in code. D needs the owner. A's weakest axis is risk (removing a worktree with work in it), covered by saving leftovers first.

### Q2. Orphan worktrees

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Remove after 7 days untouched, patch + bundle saved** | good | good | mixed | good |
| B. List weekly, owner decides | poor | good | good | good |
| C. Leave them | mixed | poor | good | good |

**A**, accepted. B puts a routine call on the owner; C leaves ~2.5 GB on the VM for ever.

## Routine choices

- **Q3** (accepted A): a disk hold in the capacity check runs the cleanup on that machine at once; if the check still holds, `pnpm store prune` and deletion of build output in idle worktrees follow; the check is asked again in the same tick. The soft early floor (B) can follow if holds keep coming.
- **Q4** (owner picked only A): the lean checkout in repos with heavy tracked media, paino first, as carehub's `scripts/lean-worktree.sh`. Not picked: a weekly store prune and deleting build output after a day idle (they run only on a disk hold, per Q3); pnpm's global virtual store.
- The rules are the same on the Mac and brother-vm (the issue's item 4): `wt-cap` already runs on each machine, the VM over ssh.

## Interfaces and seams

`libexec/wt-cap` keeps its CLI and its refusal-first `judge`. New pieces:

```python
# libexec/wt-cap
def task_of(repo: str, branch: str) -> Optional[tuple[str, int]]:
    """('owner/repo', n) from the origin remote and a dispatcher branch '<owner>/<repo>-<n>-<role>'; None otherwise."""

def task_finished(slug: str, n: int, finished: set[str]) -> bool:
    """'<slug>#<n>' is in `finished`, the set the dispatcher passes in (--finished): closed issues whose design session has ended,
    i.e. no open child ticket names it as parent (dispatcher/ledger.py parent_of, finished_trackers). wt-cap itself never
    reads GitHub issues, so the VM run over ssh needs no gh login for this rule."""

def agent_idle(path: str, hours: float = 1.0) -> Optional[bool]:
    """From `orca worktree ps --json` on this machine: True when no agent in the worktree has been active for `hours`;
    None when Orca does not list the worktree (an orphan)."""

def orphan_quiet(path: str, days: float = 7.0) -> bool:
    """The worktree's HEAD reflog, index and newest tracked or untracked file (node_modules and build output skipped) are all older than `days`."""

def save_leftovers(path, branch, folder) -> list[str]:
    """Now writes the patch (uncommitted, untracked included) AND, when HEAD has commits not on any remote, a git bundle of them."""

def judge(repo, path, branch, base, *, orca_paths) -> Verdict:
    """Verdict(remove: bool, why: str, save: bool). Order: current/main never; merged PR (today's rule);
    finished task + idle agent; orphan + quiet. Anything else: refuse with the reason, as today."""
```

```
wt-cap [--repo DIR] [--cap N] [--dry-run] [--orca] [--save-leftovers DIR] [--finished SLUG#N,...] [--disk-hold]
  --finished    finished tasks, computed by the dispatcher from the task ledger each housekeeping round (dispatcher/wtcap.py)
  --disk-hold   after the normal pass, if the machine still holds for disk: pnpm store prune, then delete build output
                (Flutter build/, .dart_tool/, test-results/, playwright-report/, untracked only) in worktrees whose agent is idle
```

```python
# dispatcher/place.py (or wtcap.py), called from read() when a machine's line says HOLD for disk
def clean_on_disk_hold(config, state, machine: str) -> tuple[bool, str]:
    """Run wt-cap --disk-hold for every repo of `machine`, then ask its capacity check again; returns the new (allowed, line)."""
```

paino (Braise-Lab/paino): `scripts/lean-worktree.sh` modelled on carehub's (sparse checkout leaving out png, jpg, gif, webp, mp4, mov, webm, pptx, pdf under `docs/wayfinder`, `docs/evidence`, `docs/research`, `qa/app-e2e-qa`, keeping anything the app or tests read), run from `orca.yaml` setup, with `--full` and `--check`.

## Test plan

- **Ticket 1** (`tests/test_wt_cap.py`, real git, fake gh and orca via `WT_CAP_GH`, `WT_CAP_ORCA`): a closed issue with an idle agent is removed; an issue not in --finished, a parent with an open child ticket (ledger test), or a working agent each refuse with its reason; an orphan 8 days quiet is removed with a bundle that restores its unpushed commit (`git bundle verify`, fetch into a scratch repo); an orphan 6 days quiet is refused; main and the current worktree are never touched. Each test red first (ADR 0029). **User-level verification run**: `wt-cap --dry-run` on every repo of the Mac and brother-vm, compared with the facts table above (the six closed-issue worktrees and the eight orphans listed as `would delete`, nothing open listed), plus the Mac's free disk, pnpm store path and unique bytes of one worktree, written into the PR. No formal model: the rule is a pure refusal-first check with few states, and the bundle makes a wrong removal recoverable.
- **Ticket 2**: a fake capacity check that holds for disk, then allows after cleanup: the start goes ahead in the same tick; one that still holds after cleanup runs the prune and the build-output step once per tick, not in a loop. No verification run: the hold is rare and the unit test drives the real loop.
- **Ticket 3** (paino): `scripts/lean-worktree.sh --check` in a fresh worktree shows the saving; the app's tests and `flutter analyze` pass in a lean worktree. Verification run: create one worktree through Orca and report its unique bytes before and after.

## Tickets

1. **software-factory: wt-cap removes orphan worktrees** (Q2). Q1 is already built by sf#701. Blocks 2.
2. **software-factory: a disk hold cleans the machine at once** (Q3). After 1.
3. **paino: lean checkout in the Orca setup** (Q4). Independent.

## Out of scope

Changing the 6 GB floor or the worktree cap; Orca's own worktree code; a weekly store prune or timed build-output deletion; pnpm's global virtual store; the main checkouts; a lean checkout for repos other than paino (carehub has one; others to be measured when they grow).

## Risks

- A closed issue reopened after its worktree went: the branch is on GitHub and the leftovers are saved; Orca creates a fresh worktree.
- `orca worktree ps` changes its output: `agent_idle` returning None for a listed worktree would make it look like an orphan; the orphan rule's 7 days is the margin, and the parse is tested against a captured sample.
- Child tickets are found by the "parent #N" line in their body (`ledger.parent_of`); a ticket filed without `--parent` would not hold its design session's worktree.

## Deferred

- Soft early floor (Q3 B): reopen if disk holds keep coming after ticket 2.
- Global virtual store (Q4 B): reopen if setup time becomes the bottleneck.
- Weekly store prune and timed build-output deletion (Q4 C, D): reopen if the disk hold path runs often.

## Open threads

None.
