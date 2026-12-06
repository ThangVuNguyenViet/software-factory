# 0030: A dependency written in words becomes a blocked-by link before the build

Date: 2026-12-06. Status: accepted. Extends ADR 0028 (stacked PRs).

## Context

Braise-Lab/recsys#16 depended on #15. The dependency was written as a comment: "Builds on #15's embeddings capability and model choice: start after #15's PR merges, or rebase on it." The CareHub design session filed both issues with plain `gh issue create`, not `dispatch file-change`. The dispatcher's blocker reader (`dispatcher/stack.py`) reads only GitHub's blocked-by links and a "Blocked by" section in the issue body, so it missed the comment.

As a result, #16 started in the same minute as #15. It idled for about 8 hours, then built without #15. Its PR #21 merged before #15's PR #23.

A check only inside `file-change` would not have seen this issue. The dispatcher is the one place every issue passes before its build.

## Decision (owner, 6 Dec 2026: accepted the recommendation on every question of the sf#649 grill)

- **The dispatcher reads prose dependencies and writes the link.** Before a build starts, it reads the issue body and the comments that people or sessions wrote. It looks for a prose dependency: a short list of dependency verbs right before `#N`, such as "builds on", "start after", "depends on", "rebase on", "stack on", "needs #N first", "requires #N", or "after #N's PR merges". When it finds one, it writes GitHub's native blocked-by link. If the API refuses, it writes a "Blocked by" section in the body instead. From there, ADR 0028 holds or stacks the build as it does for any other edge.
- **What never counts as a prose dependency:**
  - text inside quotes, backticks or a `>` quote, because that is a citation;
  - the dispatcher's own comments (state, workers, approvals, moves);
  - retro and fix issues, which cite other tickets as evidence.

  sf#649's own body quotes recsys#16 and must not block on software-factory #15.
- **`dispatch file-change --blocked-by <#N|owner/repo#N>`** (repeatable) writes the link and the section at filing. `file-change` refuses its own text when that text holds a prose dependency with no `--blocked-by`. This is the check at the filing door the factory owns.
- **The merge gate holds any PR whose ticket has an open blocker**, not only a stacked one. The tick says "merge #N first", and the owner's Merge stands until then.
- **An edge that appears after the build started:** the running implementor is told once. When the blocker is ready, it gets ADR 0028's stack message (merge the blocker's branch, base the PR on it).

## Rejected

- **A check at filing only.** recsys#16 bypassed `file-change`, and its dependency came in a comment.
- **Reading prose as an edge each tick without writing a link.** The edge would be invisible on GitHub, and nobody could remove a wrong one.
- **Asking the owner about each sentence.** That is owner attention for a fact the code can read.
- **Reading the body only.** That would have missed recsys#16.
- **Reading any "after #N".** State comments say "Next: build ... after #15" all the time.
- **Stopping and restarting a running build.** It wastes the work, and ADR 0028's merge message already covers it.
- **Letting an unstacked PR merge past an open blocker.** That is how PR #21 merged before PR #23.

## Consequences

- A dependency phrased in words outside the list is still missed. The tests keep the real recsys#16 comment and sf#649 body as fixtures, and a new miss adds a phrase.
- A misread sentence adds a wrong link, which holds a build until someone removes the link on GitHub. The tick says what it waits on.
- There is one more GitHub write per detected dependency, made once, because the link is then a native edge.
