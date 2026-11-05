# A Monitor Proposes A Fix Through The Same Review

Status: needs-triage
Type: task
Labels:
Parent: ../map.md
Blocked by: 361
Assignee:

## What

One Orca automation per live tenant system. Its `--precheck` is a script that asks AWS for alarms in ALARM state (no model call, no tokens). Only when one fires does an agent start: it collects logs, metrics and the preceding deploy, writes the root cause and the wrong shape behind it, opens a ticket, builds the fix in its own worktree, and stops at the ship hard stop like any release. It never rolls back, scales or deploys on its own; it proposes such actions in `approval.md` and waits for `ship`. A repeat alarm joins the open item instead of starting a second worker.

Precedent: OpenAI's Perf Factory proposes fixes that "re-enter the pipeline at the Codex stage"; its Sevbot "determines possible mitigations but never executes any" (Pragmatic Engineer, 15 Sep 2026).

## Needs before it starts

- The list of alarms that mean "unwell" for each system (KFC serving, CAREHUB bot), with the AWS account each lives in.
- Read-only access for the precheck and the agent (the `kfc` profile works; the default profile's key is invalid, see the gate's health notes).
