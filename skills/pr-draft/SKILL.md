---
name: pr-draft
description: Push the current branch and open or update a Draft PR in one step. Use when an implementer reaches its first milestone, or the user says "draft PR", "push and open a PR", or "update the draft".
---

# pr-draft

Run `scripts/pr-draft.sh [title]` from the repo's worktree. It pushes HEAD to a branch of the same name and opens a Draft PR, or does nothing new if one exists. It prints the PR URL.

- Title defaults to the last commit subject.
- Body: pass `PR_BODY_FILE=path` to use a file, otherwise a short template listing the branch and the commit SHA.
- Mark it ready later with `gh pr ready`. The Foreman and the owner decide the merge, never this script.
