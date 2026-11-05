# Graphs In Reports Stay Mermaid

Status: resolved
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

## Question

The ship approval page rendered each graph of `system.md` to a PNG with mermaid-cli, and agents copied that habit into wayfinder documents (the KFC integration overview and ticket 30 showed PNGs beside their `.mmd` sources). Orca's Markdown view draws Mermaid itself (owner, 2026-10-30): a graph in a Markdown report or document is a Mermaid block, never a picture.

## Answer

- `ship request-approval` copies each Mermaid block of `system.md` into `approval.md` under its heading; it no longer runs mermaid-cli (`~/.pi/agent/scripts/ship/ship.mjs`, test in `ship.test.mjs`).
- The integration overview and ticket 30 carry their graphs inline; their `.mmd` and `.png` files are deleted, as is the stale August `.codex-kfc-aws-poc-architecture/` slide render folder and its archived plan.
