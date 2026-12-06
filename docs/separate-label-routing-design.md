# The separate label and planned children stop routing and folding (sf#686)

An issue labelled `separate`, or a planned child of a design issue, is never routed into a design session and never folded into another task: it runs as its own task. The fold guess is taught that a fold needs the same code change, not the same topic, and the owner's reopen with `separate` becomes a replay case. One PR, small: the build runs as #686 itself. Visual: `docs/separate-label-routing-visual.html` (the checked statechart of a new issue on the tick, proposed flow); Today was the same model with the rule breaking.

## Terms

- **Separate**: the owner's label on an issue: it runs as its own task, never routed or folded. Avoid: standalone, opt-out flag.
- **Fold**: closing a new issue into an open task because it is the same code change (files, module or PR), never because it shares a topic. Avoid: merge, dedupe.
- **Route**: sending a new idea to an open design session as a new round, closing its issue. Avoid: fold, assign.
- **Planned child**: an issue that names its parent ("parent #n"), or whose number an open issue in the same repo lists on a list line ("- #n ..."). Avoid: sub-task, related idea.

(In `GLOSSARY.md`; decision in `docs/adr/0030-separate-and-planned-children-are-never-routed.md`.)

## Why

The owner, on the issue (6 Dec 2026): "Routing ignores the 'separate' label. On 6 Dec, carehub#1202-1205 were routed into #1153's session and #1204 was folded into #1159 (seller MCP, an unrelated change). Following the dispatcher's own comment, I added 'separate' and reopened them; the next tick routed them again into #1201's design session and closed them (16:24 UTC). Expected: an issue labelled 'separate' is never routed or folded, it runs as its own task. Also a lesson for the routing model: #1204 (TikTok Broadcast preparation) is not 'the same change' as #1159 (seller MCP agent skills) just because both mention outbound campaigns; a fold needs the same code change, not the same topic."

## Locked decisions

### 1. `separate` stops both checks (q1)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Both checks skip a separate issue; it starts its own design session next tick** | good | good | good | good |
| B. As A, and any reopen of a dispatcher-closed issue counts as separate | good | mixed | mixed | good |

**Decided A** (owner, 6 Dec 2026, accepted). B lost: sessions reopen issues too (the four carehub issues were reopened by the owner's session), so a reopen is weak evidence of intent; the label is explicit and is what the close note already asks for.

### 2. A planned child is never routed or folded, by code (q2)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Code: an issue listed on a list line of an open issue in the same repo is a planned child** | good | mixed | mixed | good |
| B. Judgement: the routing model gets the fact and guidance | mixed | mixed | mixed | mixed |
| C. Nothing in routing; sessions must file with `file-change --parent` | poor | good | poor | good |

**Decided A** (owner, 6 Dec 2026, accepted). Routing a child back into the parent that split it undoes a split the owner approved: a lost task, a hard rule, so code reads the GitHub fact. Its weak spot: an issue that mentions a number in passing would shield it, so only list lines count (`^\s*[-*]\s*#(\d+)\b`, the shape `file-change --parent` and `/to-tickets` write). B lost because a listed child is a fact, not a judgement; C lost because a hand-filed child (as on 6 Dec) is lost again.

### 3. The fold guess is taught, and the owner's redirect is recorded (q3)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Keep the guess, prompt asks for the same code change; reopen-with-separate recorded as a redirect** | good | mixed | mixed | good |
| B. Drop the guess: no file named, never folded | mixed | good | good | good |

**Decided A** (owner, 6 Dec 2026, accepted). Judgement calls stay with the model, judged by outcomes and the owner's redirects (owner, 6 Dec 2026). B is the fallback when the replay bench shows the reworded guess still folds on topic.

## Interfaces and seams

```python
# dispatcher/ledger.py
LISTED = re.compile(r'^\s*[-*]\s*#(\d+)\b', re.M)

def listed_children(tasks, repo: str) -> set[int]:
    """Issue numbers that an open issue in `repo` lists on a list line ('- #1202 Outbound layer'): planned children (ADR 0030)."""

def planned_child(task, tasks) -> bool:
    """parent_of(task) is not None, or task.number in listed_children(tasks, task.repo) (excluding the task's own body)."""

# dispatcher/route.py
def needs_intake(task, tasks=()) -> bool:
    # adds: and not task.separate and not ledger.planned_child(task, tasks)

# dispatcher/fold.py
def is_new(task, tasks=()) -> bool:
    # adds: and not ledger.planned_child(task, tasks)   (separate already skipped)

# dispatcher/classify.py
def fold_prompt(task, candidates) -> str:
    # asks: is it the SAME CODE CHANGE (the same files, module or PR) as one task? A shared topic, customer, platform or
    # feature area is not enough; answer null unless the new issue's work would be written in that task's PR.

# dispatcher/route.py
def record_redirect(state: Path, task) -> Optional[dict]:
    """A reopened issue now labelled separate whose last decision was a route ('intake of #n' in routes.jsonl) or a fold guess
    (fold-guess artifact): append {'redirect_of': <that row id>, 'to': 'new', 'why': 'owner reopened with separate'} once
    (artifact 'redirect-recorded')."""
# fold guesses are written to routes.jsonl too ({'kind': 'fold', 'facts': <candidates as fold_prompt saw them>}) so replay()
# re-asks them with fold_prompt and reports a 'fold' row beside 'open session' and 'new'.

# bin/dispatch tick: fold_new and intake pass `tasks`; record_redirect runs for each separate issue with no workers at step grill.
```

The close notes in `fold.note_for_new` and `intake` keep telling the owner to add `separate` and reopen; after this change that note is true.

## Test plan

- `tests/test_route_separate.py` (new):
  - `needs_intake` is false for a `separate` issue and for a planned child (named parent, listed on an open issue's list line); true for an issue only mentioned in prose ("see #1202").
  - `fold.is_new` is false for a planned child.
  - The 6 Dec replay: tasks shaped like carehub#1201 (body listing `- #1202 ...` to `- #1205 ...`) and #1202-1205 with and without `separate`; one `fold_new` + `intake` pass with a fake classifier that always answers "#1201" closes nothing.
  - `record_redirect` writes one redirect row for a routed issue and one for a guess-folded issue, and none the second time.
  - `replay` reports a `fold` row and counts the owner's redirect as the right answer.
- **Formal model (statechart)**: needed, because this is a lifecycle on every tick where a wrong close loses a task. `docs/models/routing/Routing.tla` (from `~/tmp/sf-686/model`, extended with a `planned` variable) is checked by TLC in the suite: the invariant `SeparateIsNeverRouted` (and `PlannedChildIsNeverRouted`) holds with the fix, breaks with `FIXED = FALSE`. Each action names its handler (`bin/dispatch#fold_new`, `bin/dispatch#intake`, `dispatcher/route.py#needs_intake`, `dispatcher/fold.py#is_new`); the `handlers` check runs with `--writes "issue', 'close'"` over `bin/dispatch dispatcher/`. Every path in `paths.json` is replayed against `needs_intake`/`is_new` in the new test, with one mutation (drop the `separate` check) shown red.
- **User-level verification run**: none; no screen changes and the dispatcher's behaviour is covered by the replay test above.
- `python3 tests/run_all.py` green before merge.

## Out of scope

- Re-filing carehub#1202-1205: the owner's session already reopened them; after the merge they run as their own tasks. They arrived unapproved because they were filed by hand; approving them is carehub's design session's call, not this change.
- The routing guidance text for design sessions (topic-level routing to a session stays as ADR 0026 says).
- Any change to how sessions file children (`file-change --parent` already writes the parent line).

## Verified facts

- `dispatcher/route.py#needs_intake` never reads `task.separate`; `dispatcher/fold.py#is_new` does (code, 6 Dec).
- Routing log `~/.orca/bots/god/routes.jsonl`: #1202/#1203 to #1153 at 16:12 UTC; all four to #1201 at 16:23-16:24 UTC, after the `separate` label was added. One answer's reason said "belongs in a new session" while sending #1202 to #1153.
- #1204's block: `fold-guess: #1159`, why "Both involve remarketing outbound campaigns"; #1205: `fold-guess: #1153`.
- carehub#1201's body lists `- #1202 ...` to `- #1205 ...`; the children's bodies never say "parent #1201", so `parent_of` missed them.
- TLC on the model: today 10 states, `SeparateIsNeverRouted` breaks in 3 steps (folded, owner reopens with separate, routed again); with the fix 6 states, the rule holds.

## Risks

- A design issue listing unrelated issue numbers on list lines shields them from routing; they then run as their own tasks (the safe side: nothing is lost).
- The reworded fold prompt may still fold on topic; the replay bench's `fold` row shows it, and q3 option B is the fallback.

## Deferred

None.

## Open threads

None.
