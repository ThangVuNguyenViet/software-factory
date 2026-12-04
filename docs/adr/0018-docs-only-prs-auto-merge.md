---
status: accepted
date: 2026-12-04
decided-by: owner ("these docs only no need research artifact. docs only auto merge", 4 Dec 2026)
---

# Docs-only PRs need no review page and merge automatically

A PR that changes only documentation merges without a review page and without owner gate 3. Documentation means Markdown files (`*.md`) and files under `docs/` or `plans/`; nothing that runs. A PR with any other file goes through the normal review page and merge gate.

This narrows ADR 0001 (the merge gate) and the worker rule in `~/AGENTS.md` that every PR builds a review page. The dispatcher checks the file list with `gh pr view --json files` and merges with `gh pr merge --merge --match-head-commit <head>` once the PR is mergeable.
