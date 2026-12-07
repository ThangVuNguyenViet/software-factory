# ADR 0035: Processes are contained per worker and swept per machine

Status: accepted, owner, 7 Dec 2026 ("agree to all"). Task: software-factory#790.

## Context

brother-vm kept dropping off the network (7 Dec 2026 diagnosis): swap 8186 of 8191 MB full, load 192 on 16 cores, cloudflared
failing until the load eased. Nothing reaped what workers leave behind: 85 grill-with-ui servers older than a day, a Pane
orchestration `pi` from 234 h earlier (Pane was retired but its daemon still ran on brother-vm), and our own diff-stream watcher
at 1.3-1.8 GB. The spawn gate said ALLOW at 12% free memory because it ignores swap. Research (`~/tmp/brother-vm-drops/research.md`)
found the common cause of dev-tool leaks (Flutter #173616, #73859, Playwright, Puppeteer, Vitest, Gradle, Claude Code and Codex
issues) is killing one tracked PID instead of the whole process group.

## Decision

1. **Contain at start, sweep as backstop.** On Linux each worker runs in its own systemd user scope; on the Mac in its own process
   group. When the task's worker ends, everything under it is killed at once. A sweep catches what escapes.
2. **Ownership by worktree.** A process belongs to the task whose worktree it runs in and goes when that worker ends, except the
   page waiting on the owner. A process of no task goes after X idle hours with nothing listening on a waiting page.
3. **Idle design sessions waiting on the owner stay** while their ticket is open (small, and they are the warm sessions to resume).
4. **4 GB memory cap per worker scope on Linux**, so a runaway build is killed alone. The Mac relies on the spawn gate.
5. **Spawn gate:** HOLD when swap is above 50% or available memory below 20% (was 10%, swap unchecked).
6. **diff-stream (ours, `plugins/diff-stream`) on brother-vm** watches the repos' main checkouts only, never worktrees,
   `node_modules`, `build` or `.dart_tool`.
7. **The sweep runs on each machine** (systemd user timer on Linux, launchd on the Mac), so it works when the Mac cannot reach the
   machine, which is when brother-vm needs it.
8. **The owner hears nothing** in normal runs: `machine doctor` shows load, swap and what was swept; one waiting-list line only
   when the same kind of process leaks again after a fix.

## Rejected

- Sweep only, by age: kills long builds, keeps short-lived junk, always one leak behind (diff-stream showed it).
- Stopping idle design sessions after 2 h: saves ~1 GB but slows the owner's next answer.
- The dispatcher tick over ssh as the only sweeper: it stops exactly when the tunnel drops.

## Done by hand, 7 Dec 2026

83 stale grill-with-ui servers killed on brother-vm (swap 8186 -> 7007 MB); Pane removed from brother-vm (pane-remote-daemon and
sf-profile-sync services disabled, the 234 h `pi` killed, files moved to `~/tmp/pane-removed-20261207`).
