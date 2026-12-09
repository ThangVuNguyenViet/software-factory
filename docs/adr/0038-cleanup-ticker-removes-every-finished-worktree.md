---
status: accepted
date: 2026-12-06
decided-by: owner (grill #665, round 1, 6 Dec 2026: accepted Q1 A, Q2 A, Q3 A; picked only the lean checkout in Q4)
---

# The cleanup ticker removes every finished worktree, not only merged ones

The owner asked (6 Dec): "do we rely on Orca, or should we have a ticker ... making sure that we clean up after use so we have room for more workers?" A ticker already existed: the dispatcher's housekeeping runs `libexec/wt-cap` every 10 minutes on every machine (ADR 0011, sf#521), with no model call. It removed a worktree only when its PR merged, so design sessions, prototypes and retros, which never open a PR, were never removed (6 on brother-vm belonged to closed issues on 6 Dec), nor were folders Orca does not list (8 on brother-vm, about 2.5 GB).

**Already built (7 Dec).** The first rule below landed before this ADR through sf#701 (ADR 0030, "a workspace lives until its task closes"): wt-cap judges a dispatcher workspace by its task and removes it once the task (or its tracker) closes, clean and pushed, with no waiting page. It refuses unpushed commits rather than bundling them (sf#744); that stands. What this ADR adds is the orphan rule, the disk-hold cleanup and the paino lean checkout.

**Decision.**
- The same ticker, in code, also removes a worktree whose issue is closed and every child ticket closed, when no Orca agent has worked in it for an hour. Its leftovers are saved first (uncommitted files as a patch, unpushed commits as a git bundle).
- An orphan worktree (not listed in Orca) untouched for 7 days is removed, its leftovers saved the same way.
- When a machine's capacity check holds for disk, the cleanup runs on that machine at once; if it still holds, the pnpm store is pruned and build output in idle worktrees is deleted; then the check is asked again in the same tick. While the disk stays full, the next cleanup waits 10 minutes from the last (owner, 8 Dec 2026, #827: "Wait 10 minutes between cleanups"), so the one-minute tick never sweeps every repo each minute.
- Repos with heavy tracked media get carehub's lean checkout (git sparse checkout) in their Orca setup, paino first.

**Rejected.** Cleanup only when the dispatcher closes a task (issues closed by hand would stay); an Orca automation where an agent decides (a hidden model call, and the rule fits in code); removal by hand. A weekly pnpm store prune and deleting build output after a day idle were offered and not picked: they run only on a disk hold. pnpm's global virtual store was not picked: node_modules is already hard-linked (or cloned on the Mac) to one store, so it buys setup speed, not disk.
