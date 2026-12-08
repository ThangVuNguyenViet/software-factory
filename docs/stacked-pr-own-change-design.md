# A PR built on an open PR stays its own change (sf#873)

A stacked PR takes main only through its base, so its diff is always its own change; a PR merged into another branch never closes its task; two
git-fact checks catch scope bleed, refused at `worker-done` and warned at the merge check and `critic-decide`. The flow is model-checked in
`docs/stacked-pr-own-change-model/Stack.tla` (the implementor moves it to `models/stack/`) (Today breaks both rules, the proposal holds them, each rule has a red twin); the checked chart is
[docs/stacked-pr-own-change-visual.html](stacked-pr-own-change-visual.html). Decided by the owner on the grill page, 8 Dec 2026 (ADR 0044). Spec approved by the owner on the grill page, 8 Dec 2026 ("Approve spec"; the proposed limit kept).

Size: medium, one ticket (this issue, sf#873), one implementor: about five touch points in code the dispatcher already has (stack upkeep,
the merged read, worker-done, critic-decide, sdlc-check) plus two doc lines.

## Terms

- **Stacked PR**: a PR whose base is another task's open PR branch instead of main (ADR 0028). Avoid: dependent PR, child PR.
- **Base**: the branch a PR is compared with and merges into. Avoid: parent, target.
- **Own change**: the diff of a PR's commits that are on neither main nor its base. Avoid: real diff, net change.
- **Scope bleed**: a PR whose diff against its base shows files outside its own change. Avoid: diff noise, drift.

## Why

From the issue (retro of #679): "#679 (a small weekly-page change) shipped as PR #688 with 4513 additions / 4593 deletions and ~60 commits ...
it merged with 'Review: none', so the real change was unreviewable".

## Verified facts (8 Dec 2026)

- #688's base was `ThangVuNguyenViet/software-factory-652-build` (PR #663, open). 7 of its 8 merge commits (#653, #659, #666, #667, #671,
  #678, #680, #684) are main's own merge commits, on `origin/main`, brought in by `git merge origin/main`; only `8ecb7521` merged another
  task's branch, its own base. The issue's "sibling PRs' work landed under #679" is wrong: their work was already on main; the stale base made
  it show in #688's diff.
- #688 merged into #663's branch at 2026-12-06T16:47:06Z; #679 closed the same second with its code off main. `dispatcher/prs.py#merged`
  reads any MERGED PR as the task's merge. `sdlc/WORKFLOW.md` step 8 tells every builder to merge main before worker-done;
  `dispatcher/stack.py#brief` tells a stacked one to merge its base: they collide.
- Peer tools (git-town, Graphite) sync a child from its parent, bottom-up: `docs/research/stacked-pr-own-change.md`.

## Locked decisions

### Q1. A build that needs an open PR still stacks on it; the stack takes main bottom-up

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Keep stacking; the base takes main first, the PR above merges its base** | good | good | mixed | mixed |
| B. Wait for the base to merge | poor | good | good | good |
| C. Rebase and force-push onto the base | good | mixed | poor | mixed |

**A**, owner accepted. B undoes ADR 0028 ("work is never blocked because I haven't merged") and ADR 0035's hot-file stacks. C rewrites
branches other sessions and review pages hold. A's weak spots: one more GitHub call per base per main move, and a base update can conflict,
which goes to the base's implementor as any conflict does (ADR 0035).

### Q2. A PR merged into another branch is not the task's merge

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Task stays open until the change is on main; the issue says where the change is** | good | good | good | good |
| B. It counts, as today | poor | poor | poor | good |

**A**, owner accepted. B loses work when a base is rescoped or closed (#663, 8 Dec).

## Routine choices

- Q3 (multi): the checks are **A, the own-change check** (diff files against base minus files the own commits touch) and **B, the
  foreign-merge check** (a merge of an open PR branch other than its base). C, a size check against the design doc, rejected: docs name
  modules, not files.
- Q4: **`worker-done` refuses** a PR with bleed, naming the files and the fix; `sdlc check --gate merge` and `critic-decide` warn;
  `critic-decide` sizes from the own change. The merge is never blocked.
- Docs (the issue's fix 3): `sdlc/WORKFLOW.md` lines 17 and 40 keep the stacking wording (Q1 A) and add the base-only rule; step 8's
  "git merge origin/main" gets "a stacked PR merges its base instead, never main, until it is retargeted". `dispatcher/stack.py#brief`
  says the same and "never merge your PR yourself: it merges after its base, into main".

## Interfaces and seams

```python
# libexec/scope_bleed.py (new; used by bin/dispatch worker-done, libexec/sdlc-check, bin/critic-decide)
@dataclass(frozen=True)
class Bleed:
    files: list[str]          # in the PR's diff against its base, touched by none of its own commits
    foreign: list[str]        # open PR branches (other than the base) merged in, e.g. "PR #680 (branch x)"
    behind: int               # commits main has that the base lacks
    def __bool__(self): return bool(self.files or self.foreign)
    def message(self) -> str: ...   # names the files, the cause and the fix ("merge origin/<base>"; "the dispatcher updates the base")

def own_commits(repo_dir: str, head: str, base_ref: str, main_ref: str) -> list[str]   # git rev-list head ^base ^main --no-merges
def check(repo_dir: str, repo: str, pr: int, gh=gh) -> Bleed                          # reads baseRefName, headRefOid, the diff's files

# dispatcher/prs.py
def merged(repo, number) -> Optional[dict]   # adds 'base': baseRefName; callers treat base != default branch as "merged elsewhere"

# dispatcher/stack.py
def upkeep(task, tasks, gh, default_branch='main') -> Upkeep
    # new kind 'base-behind': the base is open and behind main -> gh api -X PUT repos/<r>/pulls/<base>/update-branch (once per main head
    # per base, recorded as artifact 'stack-base-main'); the next tick's 'rebase' tells the implementor above to merge the new base head
def brief(task) -> str                       # + "never merge origin/main while stacked; never merge your PR yourself"

# bin/dispatch
adopt_hand_merge(task, done, ...)            # done['base'] != default: say on the issue "PR #n merged into <branch> (PR #m), not main",
                                             # reopen the issue if closed, keep the task; it is done when PR #m's merge brings it to main
worker-done --role build --pr N              # refuses when scope_bleed.check(...) is truthy, printing Bleed.message()
```

`bin/critic-decide` prints the bleed warning and passes the own change's size to the decision text; `libexec/sdlc-check --gate merge` adds
a `bleed` line (advisory, exit 0).

## Verification

- **Formal model: yes.** `docs/stacked-pr-own-change-model/Stack.tla`, moved by the implementor to `models/stack/` (Mode today/proposed, MaxMain = 2) with rules OwnChangeOnly ("the PR the owner and the
  critic read shows only the task's own change") and DoneMeansOnMain ("a task is done only when its change is on main"). Today breaks both,
  the proposal holds both, `red-*.cfg` break each. The implementor keeps the `handler:` lines true to the code, runs the statechart handler
  check, and replays `paths.json` through `stack.upkeep`, `prs.merged` + `adopt_hand_merge` and the worker-done refusal in
  `tests/test_stack_model.py`, with one mutation that turns a replay red. Why: a flow with retries and two branches moving, where a bug
  costs an unreviewable merge or lost work.
- **User-level verification run: no.** No screen changes; the owner sees the effect only on the review page, which the replay of #688
  covers.

## Test plan

- `tests/test_scope_bleed.py`: a git fixture repo replaying #688 (base branch behind main, main merged into the top) -> `files` non-empty,
  `behind` > 0, message names "merge origin/<base>"; a clean stacked PR (merged its base only) -> no bleed; a PR on main that merged main ->
  no bleed; a merged sibling open-PR branch -> `foreign` names it; a merged branch that is not an open PR -> not foreign.
- `tests/test_dispatch_stack.py`: `upkeep` on a base behind main calls update-branch once per main head, never on a merged base; the brief
  carries the two new lines.
- `tests/test_dispatch_merge.py` (or the adopt tests): a hand merge into a non-default base keeps the task open, says the branch and PR on the
  issue, reopens a closed issue; a merge into main is unchanged.
- worker-done: refuses a bleeding PR with the message, accepts a clean stacked PR and a main PR.
- `tests/test_sdlc_check.py`: the bleed line appears and exit stays 0. critic-decide: the warning prints.
- `tests/test_stack_model.py`: TLC on the four configs (today breaks both, proposed holds, each red twin breaks its rule) and the replays.

## Constraints

- A stacked branch never merges main itself while its base is open; it takes main through its base (owner, 8 Dec 2026, Q1: "Keep stacking, fix how it stays current").
- A PR merged into a branch other than main does not close its task; the task closes when the change is on main (owner, 8 Dec 2026, Q2 A).
- `dispatch worker-done` refuses a build PR with scope bleed, naming the files and the fix (owner, 8 Dec 2026, Q4 A).
- The bleed check never blocks a merge; the merge check and critic-decide only warn (owner, 8 Dec 2026, Q4 A; 3 Dec: nothing blocks a merge).
- The dispatcher updates a stacked PR's base with main at most once per main head per base (owner, 8 Dec 2026: "Keep the limit").

## Out of scope

- How stacks are chosen (ADR 0028 edges, ADR 0035 hot files): unchanged.
- Other repos' merge rules; the review page builder (it already diffs against the base, ADR 0028).
- Cleaning up past PRs (#663 is already rescoped).

## Risks

- The base update can conflict; the base's implementor gets it (ADR 0035 path), and the PR above waits on its base's new head.
- A false bleed refusal holds one worker; the #688 replay and the clean-stack fixtures guard it.
- The foreign-merge check needs the open PR list: one `gh pr list` per check.

## Deferred

None.

## Open threads

None.
