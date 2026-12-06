# Prose dependencies become blocked-by edges (sf#649)

A ticket can name another ticket as something to wait for in plain words, in its body or in a comment, for example "Builds on #15 ... start after #15's PR merges". The dispatcher will read that sentence before any build starts and write GitHub's own blocked-by link for it. From that point the build waits for the blocker or stacks on it, the same way as for any other edge (ADR 0028).

Three more changes come with it:
- `dispatch file-change` gets `--blocked-by`, and it refuses a ticket whose text names a dependency without that flag.
- The merge gate holds any PR whose blocker is still open.
- A running build is told once when its edge appears.

Decided in the sf#649 grill (owner, 6 Dec 2026; he accepted the recommendation on all five questions). ADR 0030 records the decision. The diagram is at `docs/prose-dependencies-visual.html`.

## Terms

- **Blocked-by edge**: a dependency the dispatcher reads. It is either GitHub's native blocked-by link or the issue's "Blocked by" section (ADR 0028). _Avoid_: dependency note, soft dependency.
- **Prose dependency**: a sentence in an issue's body, or in a comment a person or session wrote, that names another ticket to wait for, with no blocked-by edge behind it. _Avoid_: hint, implied dependency.
- **Stack**: ADR 0028. A blocked ticket starts on its blocker's branch once the blocker is ready, and the owner merges the PRs bottom-up. _Avoid_: chain.

## Why

This is a retro of Braise-Lab/recsys#16.
- The dependency "Builds on #15's embeddings capability and model choice: start after #15's PR merges, or rebase on it." was a comment. `dispatcher/stack.py` reads only GitHub's blocked-by links or a "Blocked by" section in the body, so it never saw the comment.
- #16 started in the same minute as #15 and found no #15 worker or PR. It idled for about 8 hours, then built without #15.
- Its PR #21 merged at 07:05, before #15's PR #23, which is still open.

The fix should be the highest-level check that stops this, which is code and not prose in AGENTS.md.

## Locked decisions

### Q1: Where a prose dependency is caught (durable)

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| **A. The dispatcher, before any build, writes the blocked-by link; file-change also states edges** | good | good | mixed | good |
| B. Only file-change refuses at filing | good | poor | poor | good |
| C. The dispatcher treats prose as an edge without writing anything | mixed | mixed | mixed | good |
| D. The dispatcher holds the build and asks the owner | poor | good | good | mixed |

**Decision: A.** The dispatcher is the one place every issue passes, however it was filed and whenever a comment arrives. The link it writes is visible on GitHub and works like any other edge, so ADR 0028's wait, stack, retarget and bottom-up merge all apply unchanged. Its weakest point is risk: a misread sentence adds a wrong link. Q2's narrow reading limits that risk, and removing the link is one click.

Why the other options lost:
- **B**: recsys#16 was filed with `gh issue create`, and its dependency came in a comment.
- **C**: the edge would be invisible, and nobody could remove a wrong one.
- **D**: it spends owner attention on a fact the code can read.

### Q2: Which sentences count (durable)

| Option | UX | Correct | Risk | Cost |
|---|---|---|---|---|
| **A. A short verb list right before #N, in the body and in people's and sessions' comments; never in quotes, backticks or `>` quotes, never in the dispatcher's own comments, not on retro or fix issues** | good | good | mixed | good |
| B. The same list, body only | mixed | poor | good | good |
| C. Any "after #N" or "on #N", state comments included | poor | mixed | poor | good |

**Decision: A.** It catches the real case and skips the false one, this issue's own quote of recsys#16, with two plain rules. Quoted text is a citation, and the dispatcher never reads its own comments. Its weakest point is risk: a dependency phrased in words outside the list is still missed. The fixtures keep the real texts, and each new miss adds a phrase.

Why the other options lost:
- **B**: it misses recsys#16, whose dependency was in a comment.
- **C**: state comments ("Next: Build from the issue body, after #15") would create links nobody meant.

## Routine choices

- **Q3: file-change takes `--blocked-by <#N|owner/repo#N>`** (repeatable). It writes the native link and a "Blocked by" section. The design-session brief names the flag next to `--parent`. file-change refuses its own text when that text holds a prose dependency and no `--blocked-by` is given. The error names the flag and the ticket it found.
- **Q4: the merge gate holds any PR whose ticket has an open blocker**, not only a stacked one. The tick says "merge #N first". The owner's Merge stands, and the merge runs once the blocker is merged or closed.
- **Q5: a build already running when its edge appears is told once** that it now depends on #N. When #N is ready, the running implementor gets ADR 0028's stack message: merge #N's branch and base the PR on it. The merge then waits per Q4.

## Verified facts

- recsys#16's dependency is its first comment, posted at 20:46:59Z, 30 seconds after the issue was created. #16's build started at 21:02Z.
- `stack.py` landed on 6 Dec at 05:12 UTC (commit 002fec6), after #16's build had started. That night nothing read edges at all. Today the comment would still be missed, because `stack.from_body` reads only the body's "Blocked by" section.
- `gh api repos/<r>/issues/<n>/dependencies/blocked_by` answers on Braise-Lab and software-factory. It returned `[]` for recsys#16.
- `Task` already has every comment while `ledger` parses the issue (`issue['comments']`). Only the dispatcher's own markers are parsed today.
- Only one skill or dispatcher brief text describes dependencies: `to-tickets` (native link or a "Blocked by" section, which is correct). No brief tells anyone to write "Builds on" or "start after". The prose in recsys came from the CareHub design session's own wording.
- `stack.merge_waits` holds only PRs with the `stack-on` artifact.

## Interfaces and seams

```python
# dispatcher/stack.py
DEPENDENCY = re.compile(...)   # builds on | start(s|ing)? after | depends on | rebase(d)? on | stack(ed)? on |
                               # needs #N first | requires #N | after #N'?s? PR (merges|lands)
def prose(text: str, repo: str, self_id: str) -> list[str]:
    """Blocker ids a sentence names as a dependency, after removing `code`, "quoted", 'quoted' and > quoted text. #N resolves to repo."""

def prose_blockers(task) -> list[str]:
    """prose() over task.body and task.notes; [] for retro or fix tasks; minus refs already an edge (native or Blocked by section)."""

def link(task, ref: str, gh) -> str:
    """Write GitHub's blocked-by link (POST repos/{task.repo}/issues/{n}/dependencies/blocked_by -f issue_id=<blocker's numeric id>);
    on failure append/extend a '## Blocked by' section in the body. Returns 'native' | 'section'."""

def merge_waits(task, tasks, gh=None) -> Optional[str]:
    """Widened: one line when any open blocker (native, section, or stack-on) is not merged/closed; None when it may merge."""

# dispatcher/ledger.py
@dataclass
class Task:
    ...
    notes: Tuple[str, ...] = ()   # bodies of comments a person or a session wrote; the dispatcher's own (markers, 'dispatch: ' moves,
                                  # 'Approved ... by owner') are left out
```

The tick (`bin/dispatch`) gets two new steps:
- **Before** `stack.plan` on a build start, and on every tick for a task at build with a live implementor: for each `ref` in `stack.prose_blockers(task)`, call `stack.link(task, ref, gh)` and `say(task, 'link', on=ref, via=...)`. When the task already has a running implementor and no stack, send it one message (`workers.message`) once per ref; record it with the artifact `prose-linked-<ref>`.
- **At the merge**: call `stack.merge_waits(task, tasks, gh)`, which now covers every open blocker.

On the command line:
- `bin/dispatch file-change ... --blocked-by REF` (repeatable) passes through to `sessions.file_change(..., blocked_by=[...])`. After the issue is created it calls `stack.link` for each ref. With no `--blocked-by`, `stack.prose(change)` returning a ref makes it return `{'ok': False, 'error': 'names #N as a dependency: add --blocked-by #N'}`.
- The design-session brief (`dispatcher/workers.py`, `dispatcher/route.py`, `dispatcher/sessions.py` text) adds `[--blocked-by <#N>]` next to `--parent`.

## Test plan

These tests go in `tests/test_dispatch_stack.py`. Write them red first, per ADR 0029's evidence gate:
1. **Fixture recsys#16.** A task whose comment is the real text "Builds on #15's embeddings capability and model choice: start after #15's PR merges, or rebase on it." gives `prose_blockers == ['Braise-Lab/recsys#15']`. Through the tick, the build does not start, `link` was called, and the tick says it waits on #15.
2. **Fixture sf#649.** The real body of this issue, which quotes "'Builds on #15 ... start after #15's PR merges'", gives no blockers. The same body on a retro or fix task gives none either.
3. The dispatcher's own state comment "Next: Build from the issue body, after #15." and the move "dispatch: grill -> build" give no blockers.
4. A ref that is already a native edge or in the Blocked by section is not linked again.
5. `link` falls back to a Blocked by section when the dependencies API fails, and `from_body` then reads it.
6. `merge_waits` holds an unstacked PR whose native blocker is open, and lets it merge once that blocker is closed.
7. A running implementor gets exactly one message for a newly linked ref.
8. `file-change` with prose and no `--blocked-by` is refused with the flag named. With `--blocked-by #15` it creates the issue and the link (fake gh).

Run the full suite with `python3 tests/run_all.py`.

**Verification run and formal model.** No user-level verification run is needed, because no screen or user-visible flow changes; this is dispatcher logic, and the tick tests drive it through the real loop with a fake gh. No formal model either: the edge reader is a pure text function, covered by the fixtures. The wait, stack and merge-order state machine is ADR 0028's, already tested in `tests/test_dispatch_stack.py`. This change only widens its inputs.

## Size

Medium, one PR, built by one implementor from this issue. The work is one module (`stack.py`), one ledger field, two tick hooks, one CLI flag and brief lines. No `/to-tickets` split.

## Out of scope

- Reading dependencies from linked PRs or from other repos' text beyond `owner/repo#N` refs.
- A model call to judge ambiguous sentences (no hidden model calls in the workflow, owner, 2 Dec).
- Back-filling links on issues that are already merged or closed.
- Hot shared files (migrations, lockfiles), which stay a design-session judgement (ADR 0028).

## Risks

- **Misread sentence:** a wrong link holds a build. The tick names the blocker, and the owner or a session removes the link on GitHub.
- **Missed phrasing:** fixtures grow with each miss.
- **Write permission:** writing the native link needs write access to the repo's issues. Where it fails, the "Blocked by" section fallback keeps the edge readable.

## Deferred

None.

## Open threads

None.
