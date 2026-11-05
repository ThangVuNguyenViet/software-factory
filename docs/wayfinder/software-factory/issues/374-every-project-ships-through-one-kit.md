# Every Project Ships Through One Kit

Status: in-progress
Type: task
Labels:
Parent: ../map.md
Blocked by: 361
Assignee:

## What

The ship script left this repository for the Pi setup, `~/.pi/agent/scripts/ship`, on PATH as `ship`, so braise, paino and any other project use the same loop whatever their language. A project names its checks in `ship.json`; `ship pairs` shows every committed PNG the branch changed (golden files included) beside main's version; one review workflow serves every project. This repository keeps its own review workflow and screenshot steps, which know the Studio.

## Acceptance

- [x] `~/.pi/agent/scripts/ship` (versioned with the Pi setup, no repository of its own) holds `ship.mjs` (pin, gate, gate-result, pairs, request-approval, record, merge, clean), `review.workflow.js` and their test (7 of 7 pass); `ship` is on PATH through `~/.pi/agent/bin`.
- [x] `scripts/ship/ship.mjs` and its test are gone from this repository; the README calls `ship`.
- [x] braise and paino have a `ship.json` naming their checks and ignore their ship reports.
- [x] The owner's global `~/AGENTS.md` says every project merges only through `ship`.
- [ ] The first braise release through the kit shows its changed golden files on the approval page.

## Answer

Owner approved fb6704e26d76 on 2026-10-29 with ship; merged as 58dae7fe2. Stays in progress until the first braise release.
