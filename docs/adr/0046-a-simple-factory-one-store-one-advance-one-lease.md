# 0046. A simple factory: one store, one advance function, one lease

Date: 2026-12-08. Decided by: the owner ("A GOOD DESIGNED WORKFLOW SOFTWARE SHOULD FEEL SUPER SIMPLE"; "YES PLEASE"; "please do").

## Question
The factory has about 1,170 commits in 14 days, 48 ADRs and about 10,000 lines of dispatcher code for a 6-step flow, and the same families of bugs keep coming back. Do we keep patching, or simplify the core?

## Decision
Simplify, per docs/simple-factory-design.md:
- The GitHub issue is the only store of a task's state (one `state:` label, approvals as comments). GOD keeps no copy.
- One function, `advance(task, event)`, moves a task. The tick calls the same function; nothing reconciles state from several places.
- A worker holds a lease on its task. `release(task)` ends everything the worker created; no sweepers or keepers.
- Two owner gates: Approve spec and Merge.
- One machine (the Mac) until a measured need for more.
- Freeze retro, judge, bench, weekly metrics, outcome, trust, fold and fix filing until 10 tasks in a row reach merge with no manual fix.
- Factory bugs go to an ad hoc worker with a plain PR, not through the factory's own flow.
- The new core is built beside the current tick (strangler), checked with a statechart/TLA+ model, then old modules are deleted one group at a time once nothing calls them.

## Why
Most repeat fixes were drift between stores (GitHub, ledger, git, Orca, page servers, GOD's files, two machines), leaks of long-lived things, and checks of checks. See the retro of 8 Dec in docs/simple-factory-design.md.

## Rejected
- Keep patching each failure with a new rule, sweeper or ADR: this is what produced the current size.
- Rewrite in place on main: too risky while real tasks run.

## Supersedes, in part
ADRs that add a reconciler or sweeper for drift between stores (0023, 0030 workspace, 0033, 0034 outage, 0035 contain, 0036, 0038, 0041) are superseded as each module is deleted; each deletion PR names the ADR it retires.
